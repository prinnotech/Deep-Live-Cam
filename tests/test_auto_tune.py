import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import modules.globals  # noqa: E402
from modules import auto_tune  # noqa: E402


class AutoTuneTest(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        self._saved = (
            modules.globals.det_size, modules.globals.live_async_swap,
            modules.globals.capture_resolution, dict(modules.globals.fp_ui),
        )
        self._save = mock.patch("modules.ui.save_switch_states")
        self.save_mock = self._save.start()

    def tearDown(self):
        self._save.stop()
        (modules.globals.det_size, modules.globals.live_async_swap,
         modules.globals.capture_resolution, fp_ui) = self._saved
        modules.globals.fp_ui = fp_ui
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def test_fast_pc_keeps_full_detection_and_sync_swap(self):
        message = auto_tune.apply_first_run_defaults(9.0, "CUDA")
        self.assertIn("fast", message)
        self.assertEqual(modules.globals.det_size, 640)
        self.assertFalse(modules.globals.live_async_swap)
        self.save_mock.assert_called_once()

    def test_medium_pc_lowers_detection_size(self):
        auto_tune.apply_first_run_defaults(60.0, "CPU")
        self.assertEqual(modules.globals.det_size, 320)
        self.assertFalse(modules.globals.live_async_swap)

    def test_slow_pc_turns_on_async_swap(self):
        auto_tune.apply_first_run_defaults(120.0, "CPU")
        self.assertEqual(modules.globals.det_size, 320)
        self.assertTrue(modules.globals.live_async_swap)

    def test_very_slow_pc_uses_smallest_detection(self):
        auto_tune.apply_first_run_defaults(400.0, "CPU")
        self.assertEqual(modules.globals.det_size, 160)

    def test_enhancers_are_switched_off(self):
        modules.globals.fp_ui["face_enhancer_gpen512"] = True
        auto_tune.apply_first_run_defaults(9.0, "CUDA")
        self.assertFalse(modules.globals.fp_ui["face_enhancer_gpen512"])

    def test_saved_settings_are_never_overridden(self):
        with open(auto_tune.SETTINGS_FILE, "w") as f:
            f.write("{}")
        modules.globals.det_size = 640
        self.assertIsNone(auto_tune.apply_first_run_defaults(400.0, "CPU"))
        self.assertEqual(modules.globals.det_size, 640)
        self.save_mock.assert_not_called()

    def test_unknown_speed_changes_nothing(self):
        self.assertIsNone(auto_tune.apply_first_run_defaults(None, "CPU"))
        self.save_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
