"""First-launch defaults matched to this PC's speed.

Runs only when there are no saved settings yet (no switch_states.json), so it
never overrides choices the user made. Speed comes from the provider check's
face-detector timing at 640x640 (modules/provider_check.py).
"""
import os
from typing import Optional

import modules.globals

SETTINGS_FILE = "switch_states.json"  # same relative path modules/ui.py uses

# Detector milliseconds at 640x640 -> tier. Measured: RTX 5050 ~9 ms,
# Intel UHD (DirectML) and fast desktop CPUs ~40-80 ms, laptop CPUs 100+ ms.
FAST_MS = 20
MEDIUM_MS = 80
VERY_SLOW_MS = 250


def apply_first_run_defaults(detector_ms: Optional[float], provider: str) -> Optional[str]:
    """Set live-mode defaults for this PC. Returns a status message, or None
    when nothing changed (settings already saved, or speed unknown)."""
    if detector_ms is None or os.path.exists(SETTINGS_FILE):
        return None

    modules.globals.capture_resolution = (640, 480)
    for enhancer in ("face_enhancer", "face_enhancer_gpen256", "face_enhancer_gpen512"):
        modules.globals.fp_ui[enhancer] = False

    if detector_ms < FAST_MS:
        tier = "fast"
        modules.globals.det_size = 640
        modules.globals.live_async_swap = False
    elif detector_ms < MEDIUM_MS:
        tier = "medium"
        modules.globals.det_size = 320
        modules.globals.live_async_swap = False
    else:
        tier = "slow"
        modules.globals.det_size = 160 if detector_ms >= VERY_SLOW_MS else 320
        # Keeps the preview fluid; expressions update as fast as the model runs.
        modules.globals.live_async_swap = True

    # Persist, so the next launch starts from these and the user can change them.
    from modules.ui import save_switch_states

    save_switch_states()
    async_text = ", async swap on" if modules.globals.live_async_swap else ""
    return (
        f"First launch: tuned for a {tier} PC ({provider}, detection "
        f"{detector_ms:.0f} ms): 640x480, det size {modules.globals.det_size}{async_text}."
    )
