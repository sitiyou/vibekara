"""Shared paths and output for scripts running the local review backend."""

import argparse
import json
import os
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kara_previwer.paths import vibekara_home
from kara_previwer.version import backend_fingerprint


def review_parser(
    description: str | None, *, session: bool = False, port: bool = False
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("KARA_REVIEW_ROOT") or vibekara_home() / "review").expanduser(),
    )
    if port:
        parser.add_argument("--port", type=int, default=18673)
    if session:
        parser.add_argument("session")
    return parser


def print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False))


def check_review_service(root: Path, port: int) -> None:
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        health = json.loads(response.read(8192))
        if not isinstance(health, dict) or not health.get("backend"):
            raise ValueError("missing backend fingerprint")
    except ConnectionRefusedError:
        return  # Publishing is also supported with the review service offline.
    except (OSError, HTTPException, ValueError) as error:
        warning = f"cannot identify review service ({error}). If serve.py is running, restart it"
    else:
        if health["backend"] != backend_fingerprint():
            warning = "review service is running different backend code. Restart serve.py from this checkout"
        elif health.get("root") != str(root.resolve()):
            warning = "review service uses a different root. Check the --root and --port passed to serve.py"
        else:
            return
    finally:
        connection.close()
    print(f"warning: port {port}: {warning}", file=sys.stderr)
