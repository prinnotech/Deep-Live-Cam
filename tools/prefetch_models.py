"""Download the models Live mode needs, so the first Live session never stalls.

Run from the repository root:  python tools/prefetch_models.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import model_downloader  # noqa: E402


def main() -> int:
    ok = True
    if not model_downloader.ensure_any(["inswapper_128_fp16.onnx", "inswapper_128.onnx"]):
        print("[setup] Could not download the face swap model.")
        ok = False
    if not model_downloader.ensure_insightface_pack("buffalo_l"):
        print("[setup] Could not download the face detection models (buffalo_l).")
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
