# Timeline markers, the clip clipboard and keyboard shortcuts

The feature stream starts at `a4c36d7201ad53c627095a06938573f1fbdcfad0` on draft #27. The seven workspace menus, Source Monitor placement, linked ripple edits, Duplicate, contextual deletion, Undo/Redo and the keyboard guide already existed.

| Command ID | Availability | Previous access | Current access | Default keys |
|---|---|---|---|---|
| `addMarker` | Open project, timeline focus for shortcut | New | Timeline → Add timeline marker | M |
| `previousMarker`, `nextMarker` | Earlier or later marker, timeline focus for shortcut | New | Timeline → Previous marker / Next marker | Unassigned |
| `markerList` | Open project | New | Timeline → Timeline markers… or grouped ruler flag | Unassigned |
| `copyClips`, `cutClips` | Supported timeline selection, unlocked for Cut | New | Edit or timeline right-click menu | Ctrl+C / Ctrl+X |
| `pasteClips` | Compatible same-project clipboard and destination | New | Edit → Paste clips or right-click a track → Paste clips at playhead | Ctrl+V |
| `duplicateBtn` | Selected editable clips | Edit | Edit → Duplicate clips | Ctrl+D |
| `deleteSelection`, `rippleDelete` | Focused Library or Timeline, ripple on Timeline | Edit and keyboard | Edit → Delete selection / Ripple delete | Delete or Backspace, add Shift for ripple on Timeline |
| `removeLibrary`, `clearLibrary` | Available library items or an existing library selection | Keyboard | Keyboard and shortcut settings | Shift+Delete or Shift+Backspace in Library, Escape clears the selection |
| `save`, `undoBtn`, `redoBtn` | Project or available history | File, Edit and toolbar | Same menus and controls | Ctrl+S, Ctrl+Z, Ctrl+Y or Ctrl+Shift+Z |
| `splitBtn`, `playBtn`, `stepBack`, `stepForward` | Editor, with the appropriate selection for Split | Toolbar, menus and keyboard | Same controls, Play / pause also in Timeline | S, Space, left / right arrow |
| `configureKeys` | Editor | New | Help → Keyboard shortcuts… | Unassigned |

### Markers

Timeline markers store absolute integer sequence ticks. A flag can survive trimming the last clip past its position. Navigating to it leaves the project and Undo history intact. The marker list can rename, move, jump to or delete a marker. [Timing, ruler grouping and recovery behavior](TIMELINE_MARKERS.md).

### Clipboard placement

1. Select one or more clips. Copy and Cut include linked camera sound. The confirmation reports how many linked companions were included. A cut captures the payload before removing anything.
2. Move the playhead to the intended first picture. The earliest selected clip begins there on paste. The other clips retain their frame offsets, source trims, effects and source references. Fresh clip and link IDs isolate each paste.
3. With **Auto-Append Media on**, paste needs free space. With it **off**, paste opens space through the existing linked ripple rules. The playhead supplies the exact frame. The snap grid used for dragging does not reposition it. A single-track payload can use a compatible selected or right-clicked target track. A multitrack payload uses its original track routing.
4. Include both sides of a transition and associated captions. Studio rejects a partial association, unsupported nested selection, invalid source, lock or incompatible placement before changing the project. Unrelated music stays in place. Undo and Redo operate once per Cut or Paste.

The clipboard lives in the project window. A successful project switch clears it. Copying metadata leaves originals and proxies in place. Duplicate retains its existing adjacent-placement behavior.

### Keyboard preferences

Open **Help → Keyboard shortcuts…**, search by command, context or key, then select the displayed binding and press the replacement keys. Clear removes the binding and Restore defaults restores all original bindings. If two commands could receive the same chord, the editor names the conflict. Commands with no assigned keys remain available in their menus.

The command menu, keyboard guide, toolbar hints and context menu read the effective bindings. Preferences are stored in the user's existing editor profile. Focused text fields, native dialogs, menu navigation, IME composition and ordinary text clipboard operations retain their local keyboard behavior. Source Monitor In/Out and local control navigation remain contextual controls.

### Windows development qualification

The installed editor was tested offline using generated camera, photograph and music sources. Review the saved fractional-rate edit, decoded output measurements, installer identity and retained test failures in the [qualification record](../VERIFICATION.md#december-5-practical-editing-tools). [Marker list](editing-tools/markers-1366.png) · [Shortcut settings](editing-tools/shortcuts-1920.png) · [Feature draft](https://github.com/JakubSoltysiak/VlogCraft/pull/28).
