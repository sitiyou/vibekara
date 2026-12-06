"""Adore inference for PyTorch CUDA and ROCm builds."""

import onnx
import torch
from onnx import numpy_helper
from torch.nn import functional as F


def load_weights(path, device):
    graph = onnx.load(path).graph
    tensors = {
        item.name: item for item in graph.initializer if item.name.startswith("Adore.")
    }
    for node in graph.node:
        if node.op_type == "Constant" and node.output[0] in (
            "/Constant_2_output_0",
            "/Constant_3_output_0",
        ):
            tensors[node.output[0]] = node.attribute[0].t
    if not tensors:
        raise ValueError("Expected the original 2x_Adore_renarchi_fp16.onnx weights")
    return {
        name: torch.from_numpy(numpy_helper.to_array(tensor).copy()).to(
            device, torch.float16
        )
        for name, tensor in tensors.items()
    }


def upscale_frames(frames, weights):
    def raw_conv(value, layer, stride=1):
        return F.conv2d(
            value,
            weights[layer + ".weight"],
            weights[layer + ".bias"],
            stride=stride,
        )

    def conv(value, layer, stride=1):
        return F.leaky_relu(raw_conv(value, layer, stride), 0.1)

    def transpose_conv(value, layer, padding=0):
        return F.conv_transpose2d(
            value,
            weights[layer + ".weight"],
            weights[layer + ".bias"],
            stride=2,
            padding=padding,
        )

    def up(value, layer):
        return F.leaky_relu(transpose_conv(value, layer), 0.1)

    def channel_attention(value, layer):
        pooled = value.float().mean(dim=(2, 3), keepdim=True).to(value.dtype)
        hidden = F.relu(
            F.conv2d(
                pooled, weights[layer + ".conv1.weight"], weights[layer + ".conv1.bias"]
            )
        )
        gate = F.conv2d(
            hidden, weights[layer + ".conv2.weight"], weights[layer + ".conv2.bias"]
        )
        return value * gate.sigmoid()

    scale = weights["/Constant_2_output_0"]
    offset = weights["/Constant_3_output_0"]
    normalized = frames * scale + offset
    base = F.interpolate(normalized, scale_factor=2, mode="nearest")
    padded = F.pad(normalized, (38, 38, 38, 38), mode="reflect")
    features = F.pixel_unshuffle(padded, 2)

    # Valid convolutions shrink the features, so the skip connections crop their inputs.
    first = "Adore.renarchi.unet1."
    skip1 = conv(conv(features, first + "conv1.conv.0"), first + "conv1.conv.2")
    down1 = conv(skip1, first + "conv1_down", stride=2)
    middle = conv(conv(down1, first + "conv2.conv.0"), first + "conv2.conv.2")
    middle = up(channel_attention(middle, first + "conv2.seblock"), first + "conv2_up")
    merged = conv(skip1[:, :, 4:-4, 4:-4] + middle, first + "conv3")
    first_output = transpose_conv(merged, first + "conv_bottom", padding=3)

    second = "Adore.renarchi.unet2."
    skip2 = conv(conv(first_output, second + "conv1.conv.0"), second + "conv1.conv.2")
    down2 = conv(skip2, second + "conv1_down", stride=2)
    skip3 = conv(conv(down2, second + "conv2.conv.0"), second + "conv2.conv.2")
    skip3 = channel_attention(skip3, second + "conv2.seblock")
    down3 = conv(skip3, second + "conv2_down", stride=2)
    middle = conv(conv(down3, second + "conv3.conv.0"), second + "conv3.conv.2")
    middle = up(
        channel_attention(middle, second + "conv3.seblock"), second + "conv3_up"
    )
    merged = conv(
        conv(skip3[:, :, 4:-4, 4:-4] + middle, second + "conv4.conv.0"),
        second + "conv4.conv.2",
    )
    merged = up(
        channel_attention(merged, second + "conv4.seblock"), second + "conv4_up"
    )
    merged = conv(skip2[:, :, 16:-16, 16:-16] + merged, second + "conv5")
    features = (
        raw_conv(merged, second + "conv_bottom") + first_output[:, :, 20:-20, 20:-20]
    )
    residual = raw_conv(features, "Adore.renarchi.conv_final")
    return (F.pixel_shuffle(residual[:, :, 1:-1, 1:-1], 2) + base - offset) / scale


def make_upscaler(model, gpu_index):
    if gpu_index >= torch.cuda.device_count():
        raise ValueError(
            f"PyTorch GPU {gpu_index} is unavailable. Use a working CUDA or ROCm build"
        )
    device = torch.device("cuda", gpu_index)
    weights = load_weights(model, device)
    platform = "ROCm" if torch.version.hip else "CUDA"
    name = f"PyTorch {platform} GPU {gpu_index} ({torch.cuda.get_device_name(device)})"

    @torch.inference_mode()
    def upscale(array, pad_width, pad_height):
        _, height, width, _ = array.shape
        frames = (
            torch.from_numpy(array.copy()).to(device, torch.float16).permute(0, 3, 1, 2)
        )
        padded = F.pad(
            frames.div_(255), (0, pad_width, 0, pad_height), mode="replicate"
        )
        scaled = upscale_frames(padded, weights)[:, :, : height * 2, : width * 2]
        pixels = (
            scaled.clamp_(0, 1).mul_(255).round_().to(torch.uint8).permute(0, 2, 3, 1)
        )
        return pixels.cpu().contiguous().numpy()

    return name, upscale
