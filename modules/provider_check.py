"""Make sure the selected ONNX Runtime execution provider really runs.

onnxruntime silently retries on the CPU when a GPU provider fails at run time
(e.g. a cuDNN build without kernels for the GPU, as on RTX 50-series). The app
then crawls at ~1 fps with no visible error. At startup we run the face
detector once per candidate provider with that fallback disabled, keep the
first one that works and fall back explicitly (CUDA -> DirectML -> CPU),
telling the user why.
"""
import os
import time
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import onnxruntime

PROBE_MODEL = os.path.join(
    os.path.expanduser("~"), ".insightface", "models", "buffalo_l", "det_10g.onnx"
)
CPU = "CPUExecutionProvider"
# Listed by the CPU build of onnxruntime but not a local accelerator.
NOT_LOCAL = {"AzureExecutionProvider"}
# Tried after the requested provider(s), in this order, if installed.
FALLBACK_ORDER = ["DmlExecutionProvider", CPU]
SHORT_NAMES = {
    "CUDAExecutionProvider": "CUDA",
    "TensorrtExecutionProvider": "TensorRT",
    "DmlExecutionProvider": "DirectML",
    "ROCMExecutionProvider": "ROCm",
    "CoreMLExecutionProvider": "CoreML",
    "OpenVINOExecutionProvider": "OpenVINO",
    CPU: "CPU",
}


@dataclass
class ProviderCheck:
    providers: List[str]
    detector_ms: Optional[float] = None
    notices: List[str] = field(default_factory=list)


def short_name(provider: str) -> str:
    return SHORT_NAMES.get(provider, provider.replace("ExecutionProvider", ""))


def _preload_gpu_libraries() -> None:
    # CUDA/cuDNN from the nvidia-* pip wheels are only found after this
    # (run.py also adds their folders to the DLL search path).
    preload = getattr(onnxruntime, "preload_dlls", None)
    if preload is not None:
        try:
            preload()
        except Exception:
            pass  # no nvidia wheels installed; the probe reports the real failure


def probe(provider: str) -> Optional[float]:
    """Milliseconds per detector run on ``provider``, or None if it fails."""
    if not os.path.isfile(PROBE_MODEL):
        return None
    if provider in ("CUDAExecutionProvider", "TensorrtExecutionProvider"):
        _preload_gpu_libraries()
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 4  # the failure is reported by us, once
    try:
        session = onnxruntime.InferenceSession(PROBE_MODEL, options, providers=[provider])
        session.disable_fallback()
        if session.get_providers()[0] != provider:
            return None
        name = session.get_inputs()[0].name
        dummy = np.random.rand(1, 3, 640, 640).astype(np.float32)
        session.run(None, {name: dummy})  # warm-up: kernel selection, allocations
        runs = 3
        started = time.perf_counter()
        for _ in range(runs):
            session.run(None, {name: dummy})
        return (time.perf_counter() - started) / runs * 1000
    except Exception:
        return None


def verify(requested: List[str]) -> ProviderCheck:
    """Pick the first provider that actually runs, starting with ``requested``."""
    available = [p for p in onnxruntime.get_available_providers() if p not in NOT_LOCAL]
    candidates = [p for p in requested if p != CPU and p in available]
    candidates += [p for p in FALLBACK_ORDER if p in available and p not in candidates]
    if CPU not in candidates:
        candidates.append(CPU)

    if not os.path.isfile(PROBE_MODEL):
        try:
            from modules.model_downloader import ensure_insightface_pack

            ensure_insightface_pack("buffalo_l")
        except Exception:
            pass
    if not os.path.isfile(PROBE_MODEL):
        # Can't test without the model; keep the request as is.
        return ProviderCheck(providers=requested or [CPU])

    result = ProviderCheck(providers=[CPU])
    failed: List[str] = []
    for provider in candidates:
        milliseconds = probe(provider)
        if milliseconds is None:
            failed.append(provider)
            continue
        result.providers = [provider] if provider == CPU else [provider, CPU]
        result.detector_ms = milliseconds
        break

    wanted = [p for p in requested if p != CPU]
    chosen = result.providers[0]
    if failed and wanted and chosen not in wanted:
        result.notices.append(
            f"{', '.join(short_name(p) for p in failed)} did not work on this PC, "
            f"using {short_name(chosen)} instead (slower). Re-run setup.bat to repair it."
        )
    return result


def report() -> int:
    """Setup check: print what works. Always returns 0 (a warning, not an error)."""
    available = [p for p in onnxruntime.get_available_providers() if p not in NOT_LOCAL]
    print(f"[setup] onnxruntime {onnxruntime.__version__}: {', '.join(short_name(p) for p in available)}")
    best = [p for p in available if p != CPU][:1]
    result = verify(best)
    chosen = short_name(result.providers[0])
    if result.detector_ms is None:
        print(f"[setup] Could not test the runtime (face models missing). Using {chosen}.")
    else:
        print(f"[setup] {chosen} works: face detection takes {result.detector_ms:.0f} ms per frame.")
    for notice in result.notices:
        print(f"[setup] WARNING: {notice}")
    return 0
