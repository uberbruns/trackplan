# Working on track plans

Plans are `.track` files, inventories are `.inventory` files. Read [FORMAT.md](FORMAT.md) before the first change.

1. Read the main file and the modules you want to change. `##` comments describe the purpose of a section.
2. Change the plan. Use only articles from `mise run parts`.
3. Check with `mise run check <main file>` and fix all errors. Exit code 0 means valid.
4. If an inventory or a size limit applies, add `--inventory <file>` and `--max-size <width>x<height>`.

Use these commands instead of writing scripts or estimating:

- `mise run topology <path>`: sidings, open ends, connections, size
- `mise run clearance <path>`: closest tracks, board margins
- `mise run room <path>`: how far a siding can be extended
- `mise run spare <path> --inventory <file>`: parts left over
- `mise run drive <file> [track]`: where a train goes if no turnout is thrown
- `mise run gap <file> <from> <to>`: offset between two track ends
- `mise run fill <length> --layout <file> --inventory <file>`: straights for a length from the parts left over

Rules:

- Do not compute coordinates by hand. Connect parts with `from`, `at` and `to`.
- End every track that meets existing track with `to`. Otherwise a gap may only show up as an info message.
- A gap message states the offset in the direction of travel at the end of the track. Where possible it names matching straights and the position to insert them.
- Do not change an inventory to make a layout buildable. It describes the parts that exist.
- Put recurring or self-contained sections into a module in a separate file.
- Document modules, tracks and turnouts with `##`: purpose and operation, not the article number.

After changes to the Python code: `mise run test`.
