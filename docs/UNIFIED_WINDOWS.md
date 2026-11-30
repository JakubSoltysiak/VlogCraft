# Experimental integrated Windows editor

| Component | Source used for this package |
|---|---|
| Native playback, proxy timing and shared-device default | `11c102f861879c19ae414f183ab66cf2155a0d1e` from #21 |
| HDR10+ mixed delivery and original audio | `8cde7fe2c62fe8b3e47bb668e93395177695a746` from #22, including independently checked portrait camera verification |
| VC-EDIT-001 | `fddcf9b50c8447819c1e830418b93c77d7e28cb3` from #23 |
| VC-EDIT-002 | `a8ead689c3ed482505ba451acdf37ac1de821a6c` from #25 |
| Windows source bootstrap | `6262d5f143a0285c317eef1a8c5daa12a8c808f3` from #24 |

Both local packaging options are enabled. Native playback and GPU project rendering remain opt-in. The latest Phase 3B recorder/fence experiment failed its ordinary comparison and remains in #21. The integration keeps the earlier native worker shipped in the previously tested editor. The experimental project worker keeps the known strict output verification and FFmpeg fallback. Windows packaging uses the qualified full FFmpeg 9.0.2 tools and WiX 3.14.1.

The integration commits combine the editor and exporter in a separate development branch. The bundle verifier checks packaged Python code from both lines, every web asset, the runtime manifest and the deployed executable. This worktree's generated files stay outside version control. The existing hosted workflow checks installation and packaging. External binary distribution still requires review of the bundled dependencies' corresponding source.
