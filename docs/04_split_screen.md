# Split screen · writing and print specification

A beat is a common starting point for two images. Write as much as each side needs. Start another beat only when the images must meet again. The longer side determines the depth on the page. A blank side lets the picture hold. There is no implied cut, speech overlap or duration in seconds.

## Try it in a scene

Open [Night Bus](../examples/Night-Bus.mmx) with `python3 moviemaster.py web examples/Night-Bus.mmx`. It is an original example. The combined location heading is one production scene.

| Control room · left | Depot · right |
|---|---|
| Lou keeps one hand on the radio. | The driver kills the lights. |
| A pencil taps twice against the desk. | Two flashes from the cab. |
| **LOU**<br>There you are. | The driver smiles. She can hear him breathing. |

Lengthen the first action. The flashes still meet the pencil taps. Delete the words describing the flashes to hold on the cab. The last beat pairs dialogue with a silent reaction. The next scene returns to full width.

## What the scripts suggest

| Source | Staging decision | Consequence for Slugline |
|---|---|---|
| [Annie Hall, therapy offices](https://imsdb.com/scripts/Annie-Hall.html) · search for “psychiatrist on the left” | The two offices stay visible while the speakers alternate. The script explicitly rules out simultaneous delivery. | Picture and speech are separate decisions. Use successive beats for the questions, with the opposite cell empty or carrying a reaction. |
| [Sugar & Spice, call waiting sequence](https://imsdb.com/scripts/Sugar-and-Spice.html) · search for “CALL WAITING BEEP” | Successive callers replace each other. A character can cross from one side to the other, and the sequence finishes full frame. | A column denotes a screen position. Swap sides locally, introduce the next caller in the following beat and return to full width without rebuilding the scene. |
| [Mike Figgis on Timecode](https://www.netribution.co.uk/features/interviews/2000/mike_figgis/1.html) and [BFI account](https://www.bfi.org.uk/sight-and-sound/reviews/timecode-live-quartet-four-cameras) | Four simultaneous takes shared a score. This is a production precedent for sustained parallel action, rather than a two-column screenplay template. | Let the entire draft use a succession of alignment points. Retain two readable columns in this version. |
| [Fountain syntax, Dual Dialogue](https://fountain.io/syntax/#section-dual-dialogue) | A caret on the second character cue denotes overlapping speech. | Keep that syntax for Dual Dialogue. A split picture must never invent overlapping lines. |

## Commands

In the web editor select a paragraph and use **Split screen**. In the terminal choose **F9 → Column**. Exit a distraction-free display to see the full toolbar.

| Command | Result |
|---|---|
| Add right side | Keep the current paragraph or speech on the left and focus an empty action on the right. |
| Pair with next paragraph | Use two existing paragraphs or complete speeches, preserving their IDs and styled text. Start on the first one. Pairing stops at scene boundaries, grouped paragraphs and hard page breaks. |
| Split whole scene | Apply a fresh right side to each free paragraph or speech up to the next heading. |
| Split whole screenplay | Convert the current draft in one undoable operation. Leave numbered headings, existing beats and dual speeches alone. Continue with new sync beats. New full-width scenes can be converted separately. |
| New sync beat | Insert two empty actions below the entire current pair. The left cell takes focus. |
| Swap sides | Exchange both sets of blocks within one beat. The cursor follows its block. |
| Resume full width | Insert a single action after the beat. Keep later beats intact. |
| Flatten this beat | Remove the grouping, retaining all paragraphs in left-then-right order. |

In the web editor, **Enter** continues in the same lane. Character and parenthetical flow to dialogue. **Option/Alt + Left or Right** jumps to the first block on that side. **Cmd/Ctrl + Enter** adds a beat. F2 through F6 still select screenplay elements. Add a full-width paragraph before using F1 for a new scene. Removing the last paragraph of one lane releases the other to full width. To hold a side, clear its text and retain the paragraph.

## Data and output

- The MMX schema adds optional `splitGroup` and `splitSide` fields per block. Each contiguous beat stores left blocks followed by right blocks. It retains block IDs, runs, revisions and breakdowns. Previous versions can read the words but may discard the grouping on save. Keep the master in this version of MMX.
- Heading, scene number and breakdown remain full width. If both locations require production reports, list the second in breakdown notes or use separate scenes. A left or right action describing a location does not create another numbered scene.
- The paginator reserves 28 character cells per side with a four-cell gutter. Character and parenthetical indents are relative to their column. A shared row is counted once in scene estimates. Right-only overflow counts. Change marks on either side reach the margin.
- A beat that fits on a fresh page moves together. Longer beats continue with a repeated left/right heading. The closing cue appears when space remains. The page grid has 54 lines. Page locks must be released to restructure beats. Recheck page breaks before locking the production draft.
- PDF carries columns. MMX carries structure. The export command emits labelled, sequential directions for Fountain, FDX and legacy formats and warns about conversion. Those directions are readable in other software. They do not reconstruct editable columns on reimport.
- For timing more precise than a beat, put an explicit cue in the action. Four-way panels, moving dividers, independent production numbers per lane, automatic timecodes and nested Dual Dialogue remain outside this version.

## Acceptance checks

1. Pair two actions above a speech. Only the two chosen actions move into columns. Undo returns the original MMX content.
2. Start on the dialogue of a speech. Its character and parenthetical stay with it. Insert a character on the right, press Enter, write a reply, then add a beat.
3. Switch between a 40-column display and Paper. Export both times. The print layout is the same.
4. Save, reopen and swap sides. Check that the selected character follows its dialogue. Flatten the beat and inspect the text order.
5. Extend only the right lane over a page break. Verify all text in PDF and the continued heading. The screen editor keeps one editable field per paragraph and links continuations to it.
