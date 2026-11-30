"""Send live preview frames to virtual webcams so apps such as WhatsApp,
Discord, Zoom or OBS can pick the swapped feed as a normal camera.

Backends (see install-virtual-camera.bat):
1. Windows 11 camera ("Deep-Live-Cam Camera", Media Foundation): a
   VCamSample-based media source in virtualcam/mfcam that reads frames from a
   shared file. Seen by every app, including WhatsApp Desktop and the Windows
   Camera app.
2. DirectShow camera ("Deep-Live-Cam Camera", softcam in virtualcam/x64):
   for older apps and Windows 10.
3. pyvirtualcam (OBS Virtual Camera, Unity Capture, v4l2loopback, macOS OBS
   extension), only when neither of the above is installed.

On Windows both 1 and 2 are fed at once when installed, so whichever camera an
app lists, it shows the live feed.
"""
import ctypes
import mmap
import os
import platform
import struct
import sys
import threading
import time
from typing import Callable, List, Optional

import cv2
import numpy as np

try:
    import pyvirtualcam
    HAS_PYVIRTUALCAM = True
except ImportError:
    pyvirtualcam = None
    HAS_PYVIRTUALCAM = False

IS_WINDOWS = platform.system() == "Windows"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAMERA_NAME = "Deep-Live-Cam Camera"

# DirectShow camera (softcam). Must match tools/build_softcam.ps1.
SOFTCAM_NAME = CAMERA_NAME
SOFTCAM_CLASS_ID = "{a446a06c-3982-4e79-a6a7-c86c5a4df556}"
SOFTCAM_DLL = os.path.join(
    REPO_ROOT, "virtualcam", "x64" if sys.maxsize > 2**32 else "Win32", "softcam.dll"
)

# Windows 11 camera. Must match virtualcam/mfcam/source (dllmain.cpp,
# FrameGenerator.h, MediaStream.cpp).
MF_CAMERA_CLASS_ID = "{83c14f95-20b4-4fe9-8929-3b0a7632b294}"
MF_CAMERA_WIDTH = 1280
MF_CAMERA_HEIGHT = 720
MF_FRAME_MAGIC = 0x56434C44  # 'DLCV'
MF_FRAME_VERSION = 1
MF_HEADER_SIZE = 64
MF_HEADER_FORMAT = "<IIIIIIQQ"  # magic, version, width, height, slot, reserved, frame, time ms
MF_FRAME_FILE = os.path.join(
    os.environ.get("ProgramData", r"C:\ProgramData"), "DeepLiveCam", "camera-frame.bin"
)


def _com_class_registered(class_id: str) -> bool:
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{class_id}\InprocServer32"):
            return True
    except OSError:
        return False


def softcam_registered() -> bool:
    """True when the DirectShow camera is registered with Windows."""
    return _com_class_registered(SOFTCAM_CLASS_ID)


def mf_camera_registered() -> bool:
    """True when the Windows 11 camera's media source is registered."""
    return (
        IS_WINDOWS
        and sys.getwindowsversion().build >= 22000
        and _com_class_registered(MF_CAMERA_CLASS_ID)
    )


def _letterbox(bgr_frame: np.ndarray, canvas: np.ndarray) -> None:
    """Scale ``bgr_frame`` into the BGRA ``canvas`` keeping its aspect ratio."""
    canvas_h, canvas_w = canvas.shape[:2]
    frame_h, frame_w = bgr_frame.shape[:2]
    scale = min(canvas_w / frame_w, canvas_h / frame_h)
    out_w, out_h = max(1, round(frame_w * scale)), max(1, round(frame_h * scale))
    x, y = (canvas_w - out_w) // 2, (canvas_h - out_h) // 2
    resized = cv2.resize(bgr_frame, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    canvas[y:y + out_h, x:x + out_w, :3] = resized
    canvas[y:y + out_h, x:x + out_w, 3] = 255


class _MediaFoundationBackend:
    """Writes frames into the shared file the Windows 11 camera reads.

    Two slots: the next frame goes into the inactive one, then the header
    publishes it, so the camera never reads a half-written frame."""

    def __init__(self):
        frame_bytes = MF_CAMERA_WIDTH * MF_CAMERA_HEIGHT * 4
        size = MF_HEADER_SIZE + 2 * frame_bytes
        os.makedirs(os.path.dirname(MF_FRAME_FILE), exist_ok=True)
        # Never truncate an existing file: the camera service may have it
        # mapped, and shrinking it under the mapping would crash its reads.
        mode = "r+b" if os.path.exists(MF_FRAME_FILE) else "w+b"
        self._file = open(MF_FRAME_FILE, mode)
        if os.path.getsize(MF_FRAME_FILE) < size:
            self._file.truncate(size)
        self._map = mmap.mmap(self._file.fileno(), size)
        self._slots = [
            np.ndarray(
                (MF_CAMERA_HEIGHT, MF_CAMERA_WIDTH, 4), np.uint8, buffer=self._map,
                offset=MF_HEADER_SIZE + index * frame_bytes,
            )
            for index in range(2)
        ]
        self._slot_input_size = [None, None]
        self._active = 0
        self._frame_number = 0
        self.device = f"{CAMERA_NAME} (Windows 11)"

    def send(self, bgr_frame: np.ndarray) -> None:
        slot = 1 - self._active
        canvas = self._slots[slot]
        if self._slot_input_size[slot] != bgr_frame.shape[:2]:
            canvas[:] = 0  # clear old letterbox bars when the input size changes
            self._slot_input_size[slot] = bgr_frame.shape[:2]
        _letterbox(bgr_frame, canvas)
        self._frame_number += 1
        self._write_header(slot, int(time.time() * 1000))
        self._active = slot

    def _write_header(self, slot: int, time_ms: int) -> None:
        struct.pack_into(
            MF_HEADER_FORMAT, self._map, 0, MF_FRAME_MAGIC, MF_FRAME_VERSION,
            MF_CAMERA_WIDTH, MF_CAMERA_HEIGHT, slot, 0, self._frame_number, time_ms,
        )

    def close(self) -> None:
        if self._map is None:
            return
        # Time 0 marks the feed stale, so the camera shows its placeholder at once.
        self._write_header(self._active, 0)
        self._slots = []
        self._map.close()
        self._map = None
        self._file.close()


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
        self.device = f"{SOFTCAM_NAME} (DirectShow)"

    def send(self, bgr_frame: np.ndarray) -> None:
        # softcam needs dimensions that are multiples of 4; crop the 0-3 px edge.
        height, width = bgr_frame.shape[:2]
        frame = np.ascontiguousarray(bgr_frame[: height - height % 4, : width - width % 4])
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
    """Lazily opens the virtual camera(s) on the first frame and reopens them
    when the frame size changes. Failures are reported once and disable output
    until ``reset()`` is called, so a missing driver never breaks the preview."""

    def __init__(self, fps: float, on_status: Optional[Callable[[str], None]] = None):
        self._fps = max(1.0, float(fps or 30.0))
        self._on_status = on_status or (lambda message: None)
        self._backends: List = []
        self._size = None
        self._failed = False
        self._lock = threading.Lock()

    @property
    def device(self) -> Optional[str]:
        return ", ".join(b.device for b in self._backends) if self._backends else None

    def send(self, bgr_frame: np.ndarray) -> None:
        if self._failed or bgr_frame is None:
            return
        height, width = bgr_frame.shape[:2]
        if width < 4 or height < 4:
            return
        with self._lock:
            if not self._backends or self._size != (width, height):
                if not self._open(width, height):
                    return
            for backend in list(self._backends):
                try:
                    backend.send(bgr_frame)
                except Exception as error:
                    self._drop(backend, f"{backend.device} stopped: {error}")

    def reset(self) -> None:
        """Close the cameras and allow a fresh attempt on the next frame."""
        with self._lock:
            self._close()
            self._failed = False

    def close(self) -> None:
        with self._lock:
            self._close()

    def _open(self, width: int, height: int) -> bool:
        self._close()
        errors = []
        if mf_camera_registered():
            try:
                self._backends.append(_MediaFoundationBackend())
            except Exception as error:
                errors.append(f"Windows 11 camera: {error}")
        if IS_WINDOWS and os.path.isfile(SOFTCAM_DLL) and softcam_registered():
            try:
                self._backends.append(_SoftcamBackend(width - width % 4, height - height % 4))
            except Exception as error:
                errors.append(f"DirectShow camera: {error}")
        if not self._backends and HAS_PYVIRTUALCAM:
            try:
                self._backends.append(_PyVirtualCamBackend(width, height, self._fps))
            except Exception as error:
                errors.append(f"pyvirtualcam: {error}")
        if not self._backends:
            hint = (
                "Run install-virtual-camera.bat once (or install OBS Studio)."
                if IS_WINDOWS else
                "Install OBS Studio, or on Linux load v4l2loopback."
            )
            detail = f" ({'; '.join(errors)})" if errors else ""
            self._fail(f"Virtual camera unavailable{detail}. {hint}")
            return False
        for error in errors:
            print(f"[DLC.VIRTUAL-CAMERA] {error}")
        self._size = (width, height)
        self._on_status(f"Virtual camera on: {self.device}")
        return True

    def _drop(self, backend, message: str) -> None:
        try:
            backend.close()
        except Exception:
            pass  # the device may already be gone; nothing left to release
        self._backends.remove(backend)
        print(f"[DLC.VIRTUAL-CAMERA] {message}")
        self._on_status(message)
        if not self._backends:
            self._failed = True

    def _close(self) -> None:
        for backend in self._backends:
            try:
                backend.close()
            except Exception:
                pass  # the device may already be gone; nothing left to release
        self._backends = []
        self._size = None

    def _fail(self, message: str) -> None:
        self._close()
        self._failed = True
        print(f"[DLC.VIRTUAL-CAMERA] {message}")
        self._on_status(message)
