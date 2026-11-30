# VC-EDIT-001 media selection and ripple insertion

## Editing

- In the Media Library, click a tile or focus it and press Space. Ctrl+click or Ctrl+Space toggles individual items. The arrow keys move focus between tiles or rows. Delete or Backspace removes the selected visible media from the project library when that panel has focus. If any selected source is used on the timeline, Studio keeps the selection and rejects the entire removal. Use **Removed** and **Restore selected** to bring an archived source back. Original files stay on disk.
- Escape clears library selection. Open dialogs, the project switcher, text entry and active drags handle their own keys first. With the timeline focused, Delete removes the selected clip and Shift+Delete runs the existing track ripple-delete command.
- Grid tiles resize with the Media Library panel and hold thumbnails in their source aspect ratio. **List** shows filename, media type, dimensions, duration and size where available. Drag the divider or focus it and use the arrow keys, Home or End. Missing items offer **Relink**.
- **Auto-Append Media** starts ON. Add and double-click append and dragging places freely. Turn it OFF to ripple-insert at the playhead using Add or double-click, or drag to choose the insertion point. A line marks the exact drop frame and shaded outlines show the affected clips at their future positions. Hold Shift while dragging to bypass snapping while staying on the sequence frame grid. A rejected drop highlights the destination and shows the reason.
- Source Monitor **Append**, **Insert at playhead** and **Overwrite at playhead** apply the selected command in either Auto-Append mode. Ripple insertion keeps linked camera audio and video in sync and leaves unrelated tracks fixed. It rejects edits that would break links, locks, transitions, effect boundaries, source handles or clip placement. Undo and Redo apply to the whole edit in one step. Auto-Append and Grid/List are user preferences saved outside project files.

## Qualification

| Environment | Observed result |
| --- | --- |
| JavaScript and local HTTP | Start, cut, interior, end and repeated insertion. Half-open source ranges at a fractional sequence rate. Linked moves and splits with a fixed soundtrack. Locked, offline, incompatible, nested, conflicting and transition-handle rejections. Preference storage survived a new server port and left the project state unchanged. |
| Edge browser with a disposable generated project | Focused Delete and Shift+Delete, simultaneous library/timeline selections, keyboard multiselect, typing, Escape with a Source Monitor dialog and with the project switcher, archive/restore and history. One to four grid columns, contained square tiles, separated rows at 2× DPI, List metadata and 252 assets. Auto-Append ON/OFF through Add, double-click and trusted drag. Exact snap and Shift bypass, explicit Source Monitor commands, linked-track lock feedback and undo/redo. A new service process restored the exact saved edit and preferences. Linked fixture source hashes matched. |
| Visible Windows WebView2 from source | Opened disposable copies of the two owner projects. On the first, linked three original MP4s in sequence order, trimmed each to three seconds and separated camera audio. Dragged a five-second photograph near the 6-second cut. The marker snapped to output frame 360 and the video and camera-audio previews moved together. The committed clips both began at frame 660 and the standalone soundtrack held its original position. Undo, Redo, Save and a fresh host reopen reproduced the saved clips and Auto-Append OFF. |
| Visible Windows WebView2 with the 78,427-picture project | Verified the full timeline opened with its original clip counts. Delete rejected an in-use photo and retained its selection. Escape deselected it, and List displayed metadata. Both original project files and all five source files exercised in the Windows sessions matched their initial SHA-256 values. |

The Windows runs used Edge WebView2 158.0.4370.45. Local screenshots and detailed receipts contain private media or paths. A browser inspection caught tile rows overlapping in a shallow high-DPI viewport. Explicit intrinsic row sizing corrected the overlap, and a repeat checked that the second row starts below the first. Two initial Windows automation attempts stopped before checking the insertion. The first selector also matched a hidden dialog's Save button. The second used a different DevTools session for drag interception and pointer dispatch. The passing repeat used the open dialog and one session for both operations.

The existing HTTP relink and legacy timing tests cover their respective file operations. Broader accessibility testing and generalized cross-track ripple policy remain open.

## Desktop project switcher

Click the project name in the top bar. New, Open and Save As use the Windows file picker. The menu shows the current file path and locally remembered projects. A recent entry opens directly. Pins and recent entries persist across restarts. Locate updates a moved entry and keeps its pin. Removing an entry or clearing history leaves the project file on disk.

Each open project keeps its own window, lock, recovery state and background jobs. Windows switches focus to an existing window for that file. A switch with pending edits offers Save, Discard and Cancel. Discard restores the last acknowledged project and edit history. Cancel keeps the edit in the current window. All three choices passed using native Windows file pickers. One test started a real export, opened a second project, and decoded all 240 pictures in the completed output from the original window.

## Packaged Windows qualification

The experimental x64 MSI contained the optional playback and project-export runtimes. SHA-256 was `E3B6DF851F172C400ACEE0CB96903FF229E574ACC54BA884CE7B852C605FD0A9` (286,310,757 bytes). An administrative Windows Installer deployment supplied the executable for all three tests below. The owner's existing installation stayed available. All bundle checks passed for packaged Python modules, web assets, icon, executable and optional runtime manifest.

| Offline Windows exercise | Result |
|---|---|
| Recent-project switch and restart | Native New/Open/Save As, pin/unpin, Locate, search, keyboard navigation, focus restoration, Save/Discard/Cancel, clear confirmation, and a concurrent 240-picture export passed. |
| Editing disposable copies of two real projects | Inserting a five-second photo at frame 360 moved the next linked picture and sound to frame 660 and kept the music fixed. Undo/redo and a new host restored the edit and user preference. The 78,427-picture project retained its clip counts. All exercised original hashes matched. |
| Program Monitor | Source, paused and advancing Live, Composited and Reference presented frames at three positions in the saved edit. The 27 observations included original playback while waiting for a verified replacement proxy and playback through the replacement. |

The first source-switcher fixture searched for a picker owned by the virtual-environment launcher PID. The corrected fixture identifies the actual editor window owner. An initial MSI export observation probed the file before publication; explicit job-status polling fixed the observer, and the output from the initial attempt also independently decoded to 240 pictures. The public drag driver initially passed a built-in method as a Playwright callback. Wrapping it in a standard callable allowed the physical repeat to complete. One CI run compared long Windows paths with their short temporary-directory aliases. Both fixtures now compare canonical paths.
