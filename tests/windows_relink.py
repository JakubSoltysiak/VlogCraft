"""Physically relink a moved generated original and reopen its existing timeline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks"), str(ROOT / "tests")]
from windows_export_workflow import complete_dialog, native_dialog
from windows_session import session


def verify(executable, results):
    results.mkdir(parents=True, exist_ok=False)
    project = results / "Travel study.vlogcraft"
    first = results / "Generated slate.png"
    Image.new("RGB", (320, 180), (68, 95, 124)).save(first)
    digest = hashlib.sha256(first.read_bytes()).digest()

    with session(executable, results / "import", offline=True, project_path=project) as (page, host, _, errors):
        page.click("#linkBtn")
        complete_dialog(native_dialog(host.pid), first)
        page.wait_for_function("state.assets.length === 1")
        page.locator(".asset-card [data-add]").click()
        page.evaluate("flushSave()")
        asset_id = page.evaluate("state.assets[0].id")
        # Saving adds normalized timing and effect defaults to new clips.
        # Compare complete persisted tracks across the missing-media and relink opens.
        tracks = json.loads(project.read_bytes())["tracks"]
        assert any(c.get("assetId") == asset_id for t in tracks for c in t["clips"])
        assert not errors, errors

    moved = results / "Moved" / first.name
    moved.parent.mkdir()
    first.rename(moved)
    with session(executable, results / "relink", offline=True, project_path=project) as (page, host, _, errors):
        assert page.evaluate("state.assets[0].missing")
        assert page.evaluate("state.tracks") == tracks
        page.get_by_role("button", name="Relink " + first.name, exact=True).click()
        complete_dialog(native_dialog(host.pid), moved)
        page.wait_for_function("path => !state.assets[0].missing && state.assets[0].path === path", arg=str(moved))
        assert page.evaluate("state.assets[0].id") == asset_id
        assert page.evaluate("state.tracks") == tracks
        assert not errors, errors

    with session(executable, results / "reopen", offline=True, project_path=project) as (page, _, __, errors):
        asset = page.evaluate("state.assets[0]")
        assert asset["id"] == asset_id and Path(asset["path"]) == moved and not asset["missing"]
        assert page.evaluate("state.tracks") == tracks
        assert not errors, errors
    assert hashlib.sha256(moved.read_bytes()).digest() == digest
    evidence = {"native_link_and_relink": True, "asset_id_preserved": True,
                "timeline_equal_after_reopen": True, "generated_original_unchanged": True}
    (results / "relink.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    verify(args.executable.resolve(), args.results.resolve())
