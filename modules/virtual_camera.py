"""Send live preview frames to a virtual webcam so apps such as WhatsApp,
Discord, Zoom or OBS can pick the swapped feed as a normal camera.

Backends, tried in order:
1. "Deep-Live-Cam Camera" (Windows): the bundled softcam DLL in virtualcam/,
   registered once with install-virtual-camera.bat. No other software needed.
2. pyvirtualcam: OBS Virtual Camera or Unity Capture on Windows,
   v4l2loopback on Linux, the OBS camera extension on macOS.
"""
import ctypes
import os
import platform
import sys
import threading
from typing import Callable, Optional

import cv2
import numpy as np

try:
    import pyvirtualcam
    HAS_PYVIRTUALCAM = True
except ImportError:
    pyvirtualcam = None
    HAS_PYVIRTUALCAM = False

IS_WINDOWS = platform.system() == "Windows"
SOFTCAM_NAME = "Deep-Live-Cam Camera"
# Must match $ClassIdDefine in tools/build_softcam.ps1.
SOFTCAM_CLASS_ID = "{a446a06c-3982-4e79-a6a7-c86c5a4df556}"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOFTCAM_DLL = os.path.join(
    REPO_ROOT, "virtualcam", "x64" if sys.maxsize > 2**32 else "Win32", "softcam.dll"
)


def softcam_registered() -> bool:
    """True when the bundled camera is registered with Windows (apps can see it)."""
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT, rf"CLSID\{SOFTCAM_CLASS_ID}\InprocServer32"
        ):
            return True
    except OSError:
        return False


class _SoftcamBackend:
    """ctypes wrapper around softcam's C API (see tools/build_softcam.ps1)."""

    _dll = None

    def __init__(self, width: int, height: int):
        if _SoftcamBackend._dll is None:
            dll = ctypes.CDLL(SOFTCAM_DLL)
            dll.scCreateCamera.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_float]
            dll.scCreateCamera.restype = ctypes.c_void_p
            dll.scDeleteCamera.argtypes = [ctypes.c_void_p]
            dll.scDeleteCamera.restype = None
            dll.scSendFrame.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            dll.scSendFrame.restype = None
            _SoftcamBackend._dll = dll
        # Framerate 0: deliver each frame immediately. A non-zero rate makes
        # scSendFrame sleep to pace frames, which would stall the live loop.
        self._handle = _SoftcamBackend._dll.scCreateCamera(width, height, 0.0)
        if not self._handle:
            raise RuntimeError("another Deep-Live-Cam instance is already using the camera")
        self.device = SOFTCAM_NAME

    def send(self, bgr_frame: np.ndarray) -> None:
        frame = np.ascontiguousarray(bgr_frame)
        _SoftcamBackend._dll.scSendFrame(self._handle, frame.ctypes.data)

    def close(self) -> None:
        if self._handle:
            _SoftcamBackend._dll.scDeleteCamera(self._handle)
            self._handle = None


class _PyVirtualCamBackend:
    def __init__(self, width: int, height: int, fps: float):
        self._camera = pyvirtualcam.Camera(
            width=width, height=height, fps=fps, fmt=pyvirtualcam.PixelFormat.BGR,
        )
        self.device = self._camera.device

    def send(self, bgr_frame: np.ndarray) -> None:
        self._camera.send(bgr_frame)

    def close(self) -> None:
        self._camera.close()


class VirtualCameraOutput:
    """Lazily opens the virtual camera on the first frame and reopens it when the
    frame size changes. Failures are reported once and disable output until
    ``reset()`` is called, so a missing driver never breaks the live preview."""

    def __init__(self, fps: float, on_status: Optional[Callable[[str], None]] = None):
        self._fps = max(1.0, float(fps or 30.0))
        self._on_status = on_status or (lambda message: None)
        self._backend = None
        self._size = None
        self._failed = False
        self._lock = threading.Lock()

    @property
    def device(self) -> Optional[str]:
        return self._backend.device if self._backend is not None else None

    def send(self, bgr_frame: np.ndarray) -> None:
        if self._failed or bgr_frame is None:
            return
        # softcam needs dimensions that are multiples of 4; crop the 0-3 px edge.
        height, width = bgr_frame.shape[:2]
        width, height = width - width % 4, height - height % 4
        if width <= 0 or height <= 0:
            return
        frame = bgr_frame[:height, :width]
        with self._lock:
            if self._backend is None or self._size != (width, height):
                if not self._open(width, height):
                    return
            try:
                self._backend.send(frame)
            except Exception as error:
                self._fail(f"Virtual camera stopped: {error}")

    def reset(self) -> None:
        """Close the camera and allow a fresh attempt on the next frame."""
        with self._lock:
            self._close()
            self._failed = False

    def close(self) -> None:
        with self._lock:
            self._close()

    def _open(self, width: int, height: int) -> bool:
        self._close()
        errors = []
        if IS_WINDOWS and os.path.isfile(SOFTCAM_DLL) and softcam_registered():
            try:
                self._backend = _SoftcamBackend(width, height)
            except Exception as error:
                errors.append(f"{SOFTCAM_NAME}: {error}")
        if self._backend is None and HAS_PYVIRTUALCAM:
            try:
                self._backend = _PyVirtualCamBackend(width, height, self._fps)
            except Exception as error:
                errors.append(f"pyvirtualcam: {error}")
        if self._backend is None:
            hint = (
                "Run install-virtual-camera.bat once (or install OBS Studio)."
                if IS_WINDOWS else
                "Install OBS Studio, or on Linux load v4l2loopback."
            )
            detail = f" ({'; '.join(errors)})" if errors else ""
            self._fail(f"Virtual camera unavailable{detail}. {hint}")
            return False
        self._size = (width, height)
        self._on_status(f"Virtual camera on: {self._backend.device} ({width}x{height})")
        return True

    def _close(self) -> None:
        if self._backend is not None:
            try:
                self._backend.close()
            except Exception:
                pass  # the device may already be gone; nothing left to release
        self._backend = None
        self._size = None

    def _fail(self, message: str) -> None:
        self._close()
        self._failed = True
        print(f"[DLC.VIRTUAL-CAMERA] {message}")
        self._on_status(message)
