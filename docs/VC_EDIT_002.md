# Professional editing workspace

The default Edit layout puts the library on the left, a centered aspect-correct Program Monitor above the timeline, and clip or sequence information on the right. The seven menus reuse the existing desktop, timeline, media and export commands. Keyboard shortcuts continue to apply to the focused editing area. A disabled menu entry displays its availability reason.

| Previous location | Current location | Operation and access |
|---|---|---|
| Header Project menu | Project name or File | Same switcher and native New, Open and Save As transactions, recent search, pins, Locate and unsaved decision. Save uses the existing persistence queue, Ctrl+S. |
| Header AI, diagnostics, shortcuts | Tools and Help | Existing AI proposal and approval dialog, local diagnostics and About/keyboard guide. Project storage opens the existing storage inspector. |
| Header Export | Primary Export button, File or Export workspace | Same delivery profiles, comparison/first export, FFmpeg route, job progress, open folder and cancellation. |
| Media Library | Left panel and File | Original link, copy, Explorer drop, filter/search, archive/restore, Relink, proxy status/cancel, Grid/List, Source and Add. Delete and Escape remain scoped; switch the panel from View. |
| Timeline transport | Program transport and Timeline | Play/pause, start, frame step, preview resolution and meter. Space and left/right arrow retain transport semantics. |
| Program toolbar | Program engine/source and Monitor options or View | Live, composited and available native playback, automatic/original sources, reference frame and paused scopes. Compact windows expose the selectors through Monitor options. |
| Timeline editing tools | Timeline toolbar or Edit | Undo/redo, split, snap, Append/Insert and quick track creation stay on the timeline. Duplicate, Delete, Ripple Delete and advanced edits use existing edit transactions. Ctrl+Z/Y/D, S and Shift+Delete remain available. |
| Timeline precision controls | Timeline and View | Snap grid, follow playhead, source insert/overwrite, add video/audio tracks and titles. Track settings, mute, visibility and lock remain on each track. Shift bypasses snapping during a drag. Zoom stays on the timeline. |
| Motion and transition tools | Clip menu and Inspector | Motion presets and transitions use the original controls, including dragging a transition to a cut. Boundary badges reopen transition settings. Split, roll, slip, slide, move, link/unlink, extract audio and nesting remain in their original command handlers. |
| Source Monitor | Library Source, Clip or Timeline placement | Frame stepping, mark in/out, append, insert and overwrite retain the source timing and placement validator. |
| Clip and Project tabs | Right Inspector | Sequence overview when empty, project settings on Project; timing, input interpretation, transform, grades, masks/effects, channel strip, animation, transitions and clip actions appear for supported media. Multiple selection exposes the existing selection command dialog. |

The Color workspace gives picture controls and paused scopes more room. Audio enlarges the timeline and audio rows and exposes the selected clip’s audio section. Export opens delivery settings and provides access back to the running job. Presets, panel visibility and sizes are saved through the existing per-user preferences service. No layout preference is written to project data or undo history. Focus a separator and use the arrow keys to resize; Home and End choose its limits. Menus support arrow navigation, Enter, Space and Escape.

## Windows verification

`tests/windows_workspace.py` imports six generated color/alignment slates, captures 1366×768, 1920×1080 and 2560×1440 WebView viewports, checks project/transport identity across layouts, invokes menus and dialogs, and starts a fresh desktop host to verify saved dimensions. `--before --entrypoint` captures the same fixture with the previous source checkout. `tests/windows_editor_workflow.py` separately operates on disposable linked-project copies, verifies originals and tests actual snapped drag/linked audio ripple, undo, redo and reopen. Private project images and paths are excluded from Git.

On Windows 11 Pro build 26300 the source desktop passed all seven menu checks, command disabled reasons, source placement and Inspector focus, curve and transition dialogs, duplicate/undo/redo, multiple selection, timeline navigation, panel resizing and restart persistence. Six generated slates produced an identical edit for each image pair. At 1366×768 the active 16:9 image grew from roughly 371×209 to 659×371 pixels. WebView emulation at 100%, 125%, 150% and 200% passed menu bounds and toolbar width; the OS display settings were left as configured. No owned processes survived. The linked-project smoke verified seven original file hashes.

| Client viewport | Previous workspace | Redesigned workspace |
|---|---|---|
| 1366×768 | [Before](workspace/before-1366.png) | [After](workspace/after-1366.png) |
| 1920×1080 | [Before](workspace/before-1920.png) | [After](workspace/after-1920.png) |
| 2560×1440 | [Before](workspace/before-2560.png) | [After](workspace/after-2560.png) |

The first development run exposed a missing static asset route. A later run found the native control’s old accessible label disagreed with the new menu label. Both were fixed. A page reload was refused by the desktop navigation guard; persistence is now verified by closing the editor cleanly and launching a new host. An earlier hosted offline run also reported a continuous-preview frame-17 mean RGB error of 7.941 against the unchanged threshold of 7. This result is retained independently of subsequent runs.
