"""Higher-resolution face swap models (256 px) from FaceFusion's model set.

inswapper_128 generates the face at 128x128, which is why teeth and fine
detail come out soft. These models generate it at 256x256. Their pre- and
post-processing follows FaceFusion's face_swapper (MIT), which defines them:

- HyperSwap 1a/1b/1c (FaceFusion, 2025, license "ResearchRAIL"):
  input = unit-length ArcFace embedding, crop aligned to the arcface_128
  template, pixels scaled to [-1, 1].
- GHOST 1/2/3 (ai-forever, 2022, Apache-2.0): input = the raw ArcFace
  embedding passed through FaceFusion's crossface_ghost converter, crop
  aligned to the arcface_112_v1 template, pixels scaled to [-1, 1].

The ArcFace embedding is insightface's buffalo_l w600k_r50, the same model
FaceFusion uses, so ``Face.embedding`` / ``Face.normed_embedding`` from our
face analyser can be fed in directly.
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

INSWAPPER = "inswapper_128"

_FACEFUSION_HF = "https://huggingface.co/facefusion/{release}/resolve/main/{file}"

# 5-point templates in [0, 1] crop coordinates (FaceFusion face_helper.py).
WARP_TEMPLATES: Dict[str, np.ndarray] = {
    "arcface_112_v1": np.array([
        [0.35473214, 0.45658929],
        [0.64526786, 0.45658929],
        [0.50000000, 0.61154464],
        [0.37913393, 0.77687500],
        [0.62086607, 0.77687500],
    ], dtype=np.float32),
    "arcface_128": np.array([
        [0.36167656, 0.40387734],
        [0.63696719, 0.40235469],
        [0.50019687, 0.56044219],
        [0.38710391, 0.72160547],
        [0.61507734, 0.72034453],
    ], dtype=np.float32),
}


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    size: int


@dataclass(frozen=True)
class SwapModel:
    key: str
    label: str
    kind: str  # "inswapper", "hyperswap" or "ghost"
    files: Tuple[ModelFile, ...] = ()
    template: str = ""
    size: int = 0
    license: str = ""


def _ff(release: str, file: str, size: int) -> ModelFile:
    return ModelFile(file, _FACEFUSION_HF.format(release=release, file=file), size)


_CROSSFACE_GHOST = _ff("models-3.4.0", "crossface_ghost.onnx", 22083800)


def _hyperswap(variant: str) -> SwapModel:
    return SwapModel(
        key=f"hyperswap_{variant}_256",
        label=f"HyperSwap {variant} (256)",
        kind="hyperswap",
        files=(_ff("models-3.3.0", f"hyperswap_{variant}_256.onnx", 402742682),),
        template="arcface_128",
        size=256,
        license="ResearchRAIL (non-commercial)",
    )


def _ghost(variant: int, size: int) -> SwapModel:
    return SwapModel(
        key=f"ghost_{variant}_256",
        label=f"GHOST {variant} (256)",
        kind="ghost",
        files=(_ff("models-3.0.0", f"ghost_{variant}_256.onnx", size), _CROSSFACE_GHOST),
        template="arcface_112_v1",
        size=256,
        license="Apache-2.0",
    )


SWAP_MODELS: Dict[str, SwapModel] = {
    m.key: m
    for m in [
        SwapModel(INSWAPPER, "Inswapper (128, fastest)", "inswapper",
                  license="Non-commercial"),
        _hyperswap("1a"),
        _hyperswap("1b"),
        _hyperswap("1c"),
        _ghost(1, 514902950),
        _ghost(2, 738727769),
        _ghost(3, 855514631),
    ]
}


def get(key: str) -> SwapModel:
    return SWAP_MODELS.get(key, SWAP_MODELS[INSWAPPER])


def download_size(model: SwapModel, models_dir: str) -> int:
    """Bytes still to download for ``model``."""
    import os

    return sum(
        f.size for f in model.files
        if not os.path.isfile(os.path.join(models_dir, f.name))
    )


def _session(path: str, providers: List[Any]) -> Any:
    import onnxruntime

    return onnxruntime.InferenceSession(path, providers=providers)


def _input_dtype(onnx_type: str) -> Any:
    return np.float16 if "float16" in onnx_type else np.float32


class Swapper256:
    """Runs a HyperSwap or GHOST model on an aligned face crop.

    Mirrors the parts of insightface's INSwapper the app uses:
    ``input_size``, ``get(..., paste_back=False) -> (bgr_fake, M)``, plus
    ``align``/``swap_aligned`` for the async live swapper.
    """

    def __init__(self, model: SwapModel, paths: Dict[str, str], providers: List[Any]):
        self.model = model
        self.input_size = (model.size, model.size)
        self._template = WARP_TEMPLATES[model.template] * model.size
        self.session = _session(paths[model.files[0].name], providers)
        self._converter = None
        if model.kind == "ghost":
            self._converter = _session(paths[_CROSSFACE_GHOST.name], providers)
        self._inputs = {i.name: _input_dtype(i.type) for i in self.session.get_inputs()}
        self._embedding_cache: Tuple[Optional[int], Optional[np.ndarray]] = (None, None)

    # -- geometry --------------------------------------------------------

    def align(self, frame: np.ndarray, kps: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        kps = np.asarray(kps, dtype=np.float32)
        M = cv2.estimateAffinePartial2D(
            kps, self._template, method=cv2.RANSAC, ransacReprojThreshold=100
        )[0]
        crop = cv2.warpAffine(
            frame, M, self.input_size,
            borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_AREA,
        )
        return crop, M

    # -- identity --------------------------------------------------------

    def _source_embedding(self, source_face: Any) -> np.ndarray:
        # The source face is fixed for a whole session; the GHOST converter
        # only needs to run when it changes.
        cached_id, cached = self._embedding_cache
        if cached_id == id(source_face) and cached is not None:
            return cached
        if self.model.kind == "hyperswap":
            embedding = np.asarray(source_face.normed_embedding, dtype=np.float32).reshape(1, -1)
        else:
            raw = np.asarray(source_face.embedding, dtype=np.float32).reshape(-1, 512)
            converted = self._converter.run(None, {"input": raw})[0]
            embedding = converted.astype(np.float32).reshape(1, -1)
        self._embedding_cache = (id(source_face), embedding)
        return embedding

    # -- inference -------------------------------------------------------

    def swap_aligned(self, source_face: Any, crop: np.ndarray, lock: Any = None) -> np.ndarray:
        blob = crop[:, :, ::-1].astype(np.float32) / 255.0
        blob = (blob - 0.5) / 0.5
        blob = np.expand_dims(blob.transpose(2, 0, 1), 0)
        feeds = {}
        for name, dtype in self._inputs.items():
            if name == "source":
                feeds[name] = self._source_embedding(source_face).astype(dtype)
            elif name == "target":
                feeds[name] = blob.astype(dtype)
        if lock is not None:
            with lock:
                out = self.session.run(None, feeds)[0][0]
        else:
            out = self.session.run(None, feeds)[0][0]
        out = out.astype(np.float32).transpose(1, 2, 0) * 0.5 + 0.5
        out = np.clip(out, 0, 1)[:, :, ::-1] * 255
        return np.ascontiguousarray(out.astype(np.uint8))

    def get(self, frame: np.ndarray, target_face: Any, source_face: Any,
            paste_back: bool = False, lock: Any = None) -> Tuple[np.ndarray, np.ndarray]:
        crop, M = self.align(frame, target_face.kps)
        return self.swap_aligned(source_face, crop, lock), M
