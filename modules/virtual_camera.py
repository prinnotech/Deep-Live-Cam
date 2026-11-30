"""Send live preview frames to a virtual webcam (OBS Virtual Camera, Unity Capture,
v4l2loopback or the macOS OBS camera extension) via pyvirtualcam.

Apps such as WhatsApp, Discord, Zoom or OBS can then pick the swapped feed as a
normal camera, without capturing the preview window.
"""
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


class VirtualCameraOutput:
    """Lazily opens the virtual camera on the first frame and reopens it when the
    frame size changes. Failures are reported once and disable output until
    ``reset()`` is called, so a missing driver never breaks the live preview."""

    def __init__(self, fps: float, on_status: Optional[Callable[[str], None]] = None):
        self._fps = max(1.0, float(fps or 30.0))
        self._on_status = on_status or (lambda message: None)
        self._camera = None
        self._size = None
        self._failed = False
        self._lock = threading.Lock()

    @property
    def device(self) -> Optional[str]:
        return self._camera.device if self._camera is not None else None

    def send(self, bgr_frame: np.ndarray) -> None:
        if self._failed or bgr_frame is None:
            return
        with self._lock:
            height, width = bgr_frame.shape[:2]
            if self._camera is None or self._size != (width, height):
                if not self._open(width, height):
                    return
            try:
                self._camera.send(cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB))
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
        if not HAS_PYVIRTUALCAM:
            self._fail("Virtual camera unavailable: pyvirtualcam is not installed.")
            return False
        try:
            self._camera = pyvirtualcam.Camera(
                width=width, height=height, fps=self._fps,
                fmt=pyvirtualcam.PixelFormat.RGB,
            )
        except Exception as error:
            self._fail(
                f"Virtual camera unavailable ({error}). On Windows install OBS Studio "
                "(and close its own virtual camera); on Linux load v4l2loopback."
            )
            return False
        self._size = (width, height)
        self._on_status(f"Virtual camera on: {self._camera.device} ({width}x{height})")
        return True

    def _close(self) -> None:
        if self._camera is not None:
            try:
                self._camera.close()
            except Exception:
                pass  # the device may already be gone; nothing left to release
        self._camera = None
        self._size = None

    def _fail(self, message: str) -> None:
        self._close()
        self._failed = True
        print(f"[DLC.VIRTUAL-CAMERA] {message}")
        self._on_status(message)
