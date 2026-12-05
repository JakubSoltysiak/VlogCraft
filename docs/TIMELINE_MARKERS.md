# Timeline markers

Choose **Timeline → Add timeline marker** to mark the displayed playhead frame. The ruler shows individual markers and groups markers that are too close to click separately. Click a single marker to jump to it, or click a group to open the marker list. **Timeline → Previous marker** and **Next marker** move to the nearest distinct position in either direction without wrapping.

Open **Timeline → Timeline markers…** to see labels and sequence timecodes in time order. Select a row to edit its label or timecode, or use **Use Playhead** to enter the current position. **Apply Changes** saves the edit. **Jump to Marker** closes the list and moves the playhead. **Delete Marker** removes the selected marker. Adding, editing and deleting markers each create a single Undo entry. Jumping creates no edit.

Markers stay at absolute sequence times when clips move, ripple, disappear, or change tracks. A marker can still be found beyond the last clip without extending playback or export. Changing the sequence frame rate preserves marker time. If the marker falls between frames at the new rate, the list uses the nearest sequence frame for its timecode and exposes the exact tick in that timecode's tooltip.

A project stores an optional top-level `markers` array of `{id, label, positionTick}` records. The tick period is exactly 1/120000 second. Every supported sequence frame period, including the 1001-based rates, is an integer number of these ticks. Marker records keep the same exact representation in the editable project, recovery draft and saved project file. Older projects open with an empty list. Invalid marker records use normal project validation and backup recovery. The existing recovery journal carries marker edits and the associated session history.
