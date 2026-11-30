import os
import sys
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import swap_models  # noqa: E402


class _FakeInput:
    def __init__(self, name, type_="tensor(float)"):
        self.name = name
        self.type = type_


class _EchoSession:
    """Returns the target input unchanged, so pre/post-processing must round-trip."""

    def __init__(self, input_type="tensor(float)"):
        self.feeds = None
        self._inputs = [_FakeInput("source", input_type), _FakeInput("target", input_type)]

    def get_inputs(self):
        return self._inputs

    def run(self, _names, feeds):
        self.feeds = feeds
        return [feeds["target"]]


class _Converter:
    def run(self, _names, feeds):
        return [feeds["input"] * 2]


def _swapper(key, session):
    swapper = swap_models.Swapper256.__new__(swap_models.Swapper256)
    model = swap_models.get(key)
    swapper.model = model
    swapper.input_size = (model.size, model.size)
    swapper._template = swap_models.WARP_TEMPLATES[model.template] * model.size
    swapper.session = session
    swapper._converter = _Converter() if model.kind == "ghost" else None
    swapper._inputs = {i.name: swap_models._input_dtype(i.type) for i in session.get_inputs()}
    swapper._embedding_cache = (None, None)
    return swapper


def _face():
    embedding = np.arange(512, dtype=np.float32)
    return SimpleNamespace(embedding=embedding,
                           normed_embedding=embedding / np.linalg.norm(embedding))


class SwapModelsTest(unittest.TestCase):
    def test_unknown_key_falls_back_to_inswapper(self):
        self.assertEqual(swap_models.get("nope").key, swap_models.INSWAPPER)

    def test_aligning_template_points_is_identity(self):
        swapper = _swapper("hyperswap_1a_256", _EchoSession())
        kps = swap_models.WARP_TEMPLATES["arcface_128"] * 256
        frame = np.random.randint(0, 255, (256, 256, 3), dtype=np.uint8)
        _crop, M = swapper.align(frame, kps)
        np.testing.assert_allclose(M, [[1, 0, 0], [0, 1, 0]], atol=1e-3)

    def test_crop_round_trips_through_normalization(self):
        session = _EchoSession()
        swapper = _swapper("hyperswap_1a_256", session)
        crop = np.random.randint(0, 255, (256, 256, 3), dtype=np.uint8)
        out = swapper.swap_aligned(_face(), crop)
        self.assertLessEqual(int(np.abs(out.astype(int) - crop).max()), 1)
        target = session.feeds["target"]
        self.assertEqual(target.shape, (1, 3, 256, 256))
        self.assertGreaterEqual(float(target.min()), -1.0)
        self.assertLessEqual(float(target.max()), 1.0)

    def test_hyperswap_gets_unit_embedding(self):
        session = _EchoSession()
        _swapper("hyperswap_1a_256", session).swap_aligned(
            _face(), np.zeros((256, 256, 3), np.uint8))
        self.assertAlmostEqual(float(np.linalg.norm(session.feeds["source"])), 1.0, places=5)

    def test_ghost_embedding_goes_through_converter(self):
        session = _EchoSession()
        face = _face()
        _swapper("ghost_1_256", session).swap_aligned(face, np.zeros((256, 256, 3), np.uint8))
        np.testing.assert_allclose(session.feeds["source"], face.embedding.reshape(1, -1) * 2)

    def test_fp16_inputs_are_cast(self):
        session = _EchoSession("tensor(float16)")
        _swapper("hyperswap_1a_256", session).swap_aligned(
            _face(), np.zeros((256, 256, 3), np.uint8))
        self.assertEqual(session.feeds["target"].dtype, np.float16)


if __name__ == "__main__":
    unittest.main()
