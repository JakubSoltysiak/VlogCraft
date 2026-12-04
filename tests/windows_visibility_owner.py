"""Verify foreground attribution and occlusion of an actual owned desktop window on Windows."""
import argparse
import ctypes
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from window_geometry import owned_window
from window_visibility import WindowVisibility
from windows_session import session


def check(executable, results):
    results.mkdir(parents=True, exist_ok=False)
    observations = []
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    with session(executable, results / "host", offline=True) as (_, process, __, errors):
        editor = owned_window(process)
        editor_pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(editor), ctypes.byref(editor_pid))
        for mode, focused in (("visible", True), ("editor-covered-unfocused", False), ("visible", True)):
            with WindowVisibility(process, mode) as probe:
                time.sleep(.25)
                probe.sample()
                actual_foreground = user32.GetForegroundWindow() == editor
                observation = probe.rows[-1]
                observations.append({
                    "mode": mode, "editor_is_launcher": editor_pid.value == process.pid,
                    "editor_has_foreground": actual_foreground, "observer_foreground": observation["foreground_owned"],
                    "center_unobscured": observation["preview_center_unobscured"], "expected": focused,
                })
        assert not errors, errors
    (results / "focus.json").write_text(json.dumps(observations, indent=2) + "\n", encoding="utf8")
    print(json.dumps(observations))
    for row in observations:
        assert row["editor_has_foreground"] == row["expected"], row
        assert row["observer_foreground"] == row["editor_has_foreground"], row
        assert row["center_unobscured"] == row["expected"], row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("results", type=Path)
    arguments = parser.parse_args()
    check(arguments.executable.resolve(), arguments.results.resolve())
