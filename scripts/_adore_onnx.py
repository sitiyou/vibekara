"""Adore inference using the original ONNX graph."""

from importlib.util import find_spec

import numpy as np
import onnxruntime as ort


def make_upscaler(model, provider, gpu_index, input_shape):
    available = ort.get_available_providers()
    if provider is None:
        if "CUDAExecutionProvider" in available:
            provider = "cuda"
        elif find_spec("onnxruntime_ep_webgpu") is not None:
            provider = "webgpu"
        else:
            provider = "cpu"
    if provider == "cpu" and gpu_index is not None:
        raise ValueError("--gpu-index requires a GPU provider")
    gpu_index = gpu_index or 0
    options = ort.SessionOptions()
    if provider != "cpu":
        # Adore labels the NCHW spatial axes "width" and "height", in that order.
        # Specialize the input so ORT can fold shape calculations before GPU partitioning.
        for axis, size in zip(
            ("batch_size", "width", "height"), input_shape, strict=True
        ):
            options.add_free_dimension_override_by_name(axis, size)
        options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")

    device_label = ""
    providers = None
    if provider == "cuda":
        name = "CUDAExecutionProvider"
        if name not in available:
            raise ValueError(
                "ONNX Runtime CUDA is unavailable. Install onnxruntime-gpu with matching CUDA and cuDNN libraries"
            )
        ort.preload_dlls()
        providers = [(name, {"device_id": gpu_index})]
    elif provider == "webgpu":
        import onnxruntime_ep_webgpu as webgpu

        name = webgpu.get_ep_name()
        ort.register_execution_provider_library(name, webgpu.get_library_path())
        devices = [device for device in ort.get_ep_devices() if device.ep_name == name]
        if gpu_index >= len(devices):
            raise ValueError(
                f"ONNX Runtime WebGPU GPU {gpu_index} is unavailable ({len(devices)} detected)"
            )
        device = devices[gpu_index]
        options.add_provider_for_devices([device], {"preferredLayout": "NHWC"})
        if pci_bus_id := device.device.metadata.get("pci_bus_id"):
            device_label = f" ({pci_bus_id})"
    else:
        name = "CPUExecutionProvider"
        providers = [name]

    try:
        session = ort.InferenceSession(
            model, sess_options=options, providers=providers, enable_fallback=False
        )
    except Exception as error:
        raise RuntimeError(
            f"ONNX Runtime {provider} failed to load Adore: {error}"
        ) from error
    session.disable_fallback()
    if name not in session.get_providers():
        raise RuntimeError(f"ONNX Runtime did not initialize {name}")
    input_name = session.get_inputs()[0].name
    batch_size, _, _ = input_shape

    def upscale(array, pad_width, pad_height):
        count, height, width, _ = array.shape
        # GPU sessions use a fixed batch. Repeat the last frame for the final partial batch.
        pad_batch = batch_size - count if provider != "cpu" else 0
        padded = np.pad(
            array,
            ((0, pad_batch), (0, pad_height), (0, pad_width), (0, 0)),
            mode="edge",
        )
        frames = padded.transpose(0, 3, 1, 2).astype(np.float32) / 255
        frames = np.ascontiguousarray(frames, dtype=np.float16)
        try:
            (scaled,) = session.run(None, {input_name: frames})
        except Exception as error:
            raise RuntimeError(
                f"ONNX Runtime {provider} inference failed: {error}"
            ) from error
        visible = scaled[:count, :, : height * 2, : width * 2].astype(np.float32)
        pixels = np.rint(np.clip(visible, 0, 1) * 255).astype(np.uint8)
        return pixels.transpose(0, 2, 3, 1)

    hardware = (
        "CPU"
        if provider == "cpu"
        else f"{provider.upper() if provider == 'cuda' else 'WebGPU'} GPU {gpu_index}"
    )
    return f"ONNX Runtime {hardware}{device_label}", upscale
