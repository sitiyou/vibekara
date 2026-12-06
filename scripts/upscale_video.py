"""Produce a 2× Adore video track using the renarchi FP16 ONNX weights."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np

MATRICES = ("bt709", "fcc", "bt470bg", "smpte170m", "smpte240m", "bt2020nc")
RANGES = {"tv": "limited", "pc": "full"}


def probe_video(path):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_frames",
            "-show_streams",
            "-show_entries",
            (
                "stream=width,height,avg_frame_rate,time_base,sample_aspect_ratio,color_range,"
                "color_space,color_transfer,color_primaries:stream_side_data=rotation:"
                "frame=best_effort_timestamp,width,height,interlaced_frame"
            ),
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    if result.stderr:
        raise ValueError(result.stderr.strip())
    metadata = json.loads(result.stdout)
    frames = metadata.get("frames", [])
    if not frames:
        raise ValueError("Input must contain a decodable video track")
    stream = metadata["streams"][0]
    if any(item.get("rotation") for item in stream.get("side_data_list", [])):
        raise ValueError("Apply the video rotation before upscaling")
    width, height = stream["width"], stream["height"]
    if any(
        frame["width"] != width
        or frame["height"] != height
        or frame["interlaced_frame"]
        for frame in frames
    ):
        raise ValueError("Input must be progressive video with fixed dimensions")
    timestamps = [frame.get("best_effort_timestamp") for frame in frames]
    rate = Fraction(stream["avg_frame_rate"])
    ticks_per_frame = 1 / (rate * Fraction(stream["time_base"]))
    # Container time bases can round a constant-rate frame to the nearest tick.
    if any(
        pts is None or abs(pts - timestamps[0] - index * ticks_per_frame) > 1
        for index, pts in enumerate(timestamps)
    ):
        raise ValueError(
            "Input must have constant frame timing. Convert it to CFR before upscaling"
        )
    return stream, rate, len(frames)


def render(args, output, stream, rate, frame_count):
    width, height = stream["width"], stream["height"]
    pad_width, pad_height = -width % 8, -height % 8
    if min(width + pad_width, height + pad_height) <= 38:
        raise ValueError("Input is too small for Adore's reflection padding")
    if stream.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        raise ValueError("Adore video processing requires SDR input")
    matrix = args.matrix or stream.get("color_space")
    color_range = args.range or stream.get("color_range")
    if matrix not in MATRICES:
        raise ValueError("Confirm the source color matrix and pass it with --matrix")
    if color_range not in RANGES:
        raise ValueError(
            "Confirm the source color range and pass --range tv or --range pc"
        )
    batch_size = min(args.batch, frame_count)
    if args.backend == "onnx":
        from _adore_onnx import make_upscaler

        name, upscale = make_upscaler(
            args.model,
            args.provider,
            args.gpu_index,
            (batch_size, height + pad_height, width + pad_width),
        )
    else:
        from _adore_pytorch import make_upscaler

        name, upscale = make_upscaler(args.model, args.gpu_index or 0)
    print(f"Adore inference: {name}", file=sys.stderr, flush=True)

    ffmpeg = ["ffmpeg", "-v", "error", "-nostdin", "-xerror"]
    decode = [
        *ffmpeg,
        "-noautorotate",
        "-i",
        str(args.input),
        "-map",
        "0:v:0",
        "-fps_mode",
        "passthrough",
        "-frames:v",
        str(frame_count),
        "-vf",
        f"scale=in_color_matrix={matrix}:in_range={RANGES[color_range]}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    color_params = [f"colorspace={matrix}", f"range={RANGES[color_range]}"]
    for key, param in (
        ("color_primaries", "color_primaries"),
        ("color_transfer", "color_trc"),
    ):
        if stream.get(key) not in (None, "unknown", "unspecified"):
            color_params.append(f"{param}={stream[key]}")
    filters = [
        f"scale=out_color_matrix={matrix}:out_range={RANGES[color_range]}",
        "setparams=" + ":".join(color_params),
    ]
    sar = stream.get("sample_aspect_ratio")
    if sar not in (None, "N/A", "0:1"):
        filters.append(f"setsar={sar.replace(':', '/')}:max=65535")
    encode = [
        *ffmpeg,
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{width * 2}x{height * 2}",
        "-framerate",
        str(rate),
        "-i",
        "pipe:0",
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(args.crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]

    frame_bytes = width * height * 3
    with (
        subprocess.Popen(decode, stdout=subprocess.PIPE) as decoder,
        subprocess.Popen(encode, stdin=subprocess.PIPE) as encoder,
    ):
        try:
            for start in range(0, frame_count, args.batch):
                current_batch = min(args.batch, frame_count - start)
                raw = decoder.stdout.read(current_batch * frame_bytes)
                if len(raw) != current_batch * frame_bytes:
                    raise ValueError(
                        f"FFmpeg stopped decoding at frame {start + len(raw) // frame_bytes}"
                    )
                array = np.frombuffer(raw, dtype=np.uint8).reshape(
                    current_batch, height, width, 3
                )
                encoder.stdin.write(upscale(array, pad_width, pad_height).tobytes())
            encoder.stdin.close()
            decode_status, encode_status = decoder.wait(), encoder.wait()
            if decode_status or encode_status:
                raise ValueError(
                    f"FFmpeg failed (decode exit {decode_status}, encode exit {encode_status})"
                )
        finally:
            for process in (decoder, encoder):
                if process.poll() is None:
                    process.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="constant-rate SDR source")
    parser.add_argument(
        "output", type=Path, help="new MP4 containing only the video track"
    )
    parser.add_argument(
        "--model", type=Path, required=True, help="2x_Adore_renarchi_fp16.onnx"
    )
    parser.add_argument(
        "--backend",
        choices=("onnx", "pytorch"),
        default="onnx",
        help="inference backend (default: onnx)",
    )
    parser.add_argument(
        "--provider",
        choices=("cuda", "webgpu", "cpu"),
        help="ONNX Runtime provider (default: use the installed runtime)",
    )
    parser.add_argument(
        "--gpu-index", type=int, help="index for the selected GPU provider (default: 0)"
    )
    parser.add_argument("--limit", type=int, help="process only the first N frames")
    parser.add_argument(
        "--batch", type=int, default=4, help="inference batch size (default: 4)"
    )
    parser.add_argument(
        "--crf", type=int, default=16, help="H.264 quality (default: 16)"
    )
    parser.add_argument(
        "--matrix",
        choices=MATRICES,
        help="set the source matrix if its tag is missing or wrong",
    )
    parser.add_argument(
        "--range",
        choices=RANGES,
        help="set the source range if its tag is missing or wrong",
    )
    args = parser.parse_args()
    if args.provider is not None and args.backend != "onnx":
        parser.error("--provider applies only to the ONNX backend")
    if args.gpu_index is not None and args.gpu_index < 0:
        parser.error("--gpu-index must be nonnegative")
    if args.output.suffix.lower() != ".mp4":
        parser.error("output must use the .mp4 extension")
    if args.output.exists() or args.output.is_symlink():
        parser.error(f"output already exists: {args.output}")
    if args.batch < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--batch and --limit must be positive")
    if not 0 <= args.crf <= 51:
        parser.error("--crf must be between 0 and 51")
    try:
        stream, rate, frame_count = probe_video(args.input)
        if args.limit is not None:
            frame_count = min(frame_count, args.limit)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as directory:
            temp_output = Path(directory) / "video.mp4"
            render(args, temp_output, stream, rate, frame_count)
            os.link(temp_output, args.output)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{parser.prog}: {error.stderr or error}\n")
    except (
        ImportError,
        KeyError,
        OSError,
        RuntimeError,
        ValueError,
        ZeroDivisionError,
    ) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(
        f"{args.output}: {stream['width'] * 2}x{stream['height'] * 2}, {rate} fps, {frame_count} frames"
    )


if __name__ == "__main__":
    main()
