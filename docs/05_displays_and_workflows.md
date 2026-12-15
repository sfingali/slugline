# Displays, co-writing and backup

## Display choices

Open **Display** from the standard toolbar to change the view locally. This route leaves the screenplay's act cap and Ritual setting alone. **DOS Ritual** also enables the document's ritual preferences. Choose **Exit** to regain the full editor. The display and scale choices are stored in the browser when available. They never enter the PDF.

| Writing view | Intended use | Design |
|---|---|---|
| Paper | Read a draft in daylight | Warm ivory, rust headings, 17 px Courier, 76-character outer measure. A quiet rule separates pages. |
| Beat focus | Stage action against a reaction | Teal charcoal, a fine amber marker and dimmed surrounding paragraphs. Both sides remain bright when either side has focus. |
| Typewriter | Draft long passages without looking down | Pale green-grey, 19 px monospaced text, a highlighted line of action and vertical space at both ends. Keeps short active paragraphs near the centre on focus and typing. Tall paragraphs scroll normally. |
| Midnight | Late writing on dark displays | Black background, cool grey type and muted violet headings. No scanlines or bloom. |
| Prose | Read the rhythm of a scene | 21 px Georgia with a narrower measure, deep plum ink and compact sans-serif character cues. The scene and dialogue structure remains editable. |
| Daylight | Large, clear text | 22 px system sans, black on white, blue headings and a visible focus outline. Smaller windows reduce the type size. |

These six views keep display selection, cards, exit and basic status in reach. Use the keyboard to insert elements. The typefaces are local. Writing measures describe screen presentation and do not change pagination.

### Low-resolution modes

| Mode | Logical display | Treatment |
|---|---:|---|
| DOS 80×25 | 720 × 400 | Plain IBM 9×16 cells, inverse menu and status strips, function keys, native caret. Select white, amber or green. |
| Blue 80×25 | 720 × 400 | Navy background, near-white type, cyan secondary details. The palette stays fixed. |
| DOS 80×43 | 720 × 688 | Taller text surface for an exchange or extended action. Same cell proportions at a smaller fitted scale. |
| DOS 40×25 | 360 × 400 | Wide glyphs relative to the window. Narrow wrapped action, compact controls, two slim lanes, no key strip. |

These are logical viewports including UI rows. They use the embedded VGA font and ordinary editable text. They simulate text displays, without CPU emulation. The print width stays at 60 character cells. For full monitor optics select **1988 VGA**. **Subtle** keeps a light raster. **Off** uses flat text.

**Fit** selects the largest whole-device-pixel multiplier that fits. The 1× through 4× choices are ceilings. On an undersized screen the view scales down. If even one physical pixel per source pixel cannot fit, fractional reduction preserves the full viewport. An 80×25 screen in a 1440 × 900 window at device scale 2 fits at 2×. The 40-column view is the better choice on a very narrow display.

The new modes have no continuous animation loop. The editor scales one fixed surface, batches text-area height measurements, coalesces resize events and indexes status-line rows once per layout. Cursor motion does not re-run the print paginator. With motion reduction enabled the old CRT modes also suppress the moving band and flicker.

## Writing together

From the checkout run the following command on the host.

```sh
python3 moviemaster.py web examples/Night-Bus.mmx --room --port 8765
```

1. The terminal prints a private link with a fresh random key. Each writer opens the full link in a modern browser and chooses a name. Test on one machine with two windows. The room has its own focused editor.
2. For separate computers, use a private tunnel to the host. For example, a collaborator who already has authorised SSH access can run `ssh -N -L 8765:127.0.0.1:8765 user@host` on their computer, then open the same invitation URL. Replace the account and hostname with the actual SSH destination. Keep the tunnel open. A loopback link by itself works only on the host.
3. Put one writer in each column. Edit directly. **Enter** appends an element. **+ After** uses the element selector. **Split**, **+ Beat** and **Full width** handle basic staging. Return to the regular editor for reports, full structural editing or display modes.
4. Edits are submitted after a short pause. Active clients normally check for changes every 1.2 seconds. Other writers' chosen names appear at their current paragraphs. A live revision indicates server acknowledgement. It does not confirm a disk write. Wait for the final revision, choose **Back up**, then download MMX before stopping the host.
5. The host can stop the session with Ctrl+C. Restarting generates a different invitation. Open the downloaded or backed-up MMX for the next session. The source file stays unchanged.

**Conflicts.** A text edit names a stable paragraph ID and the version that writer saw. Concurrent changes to different paragraphs are accepted independently. A same-paragraph conflict presents both texts. Edit the local draft to combine them and submit, or keep the shared text. A stale insertion must be repeated after refresh. There is no character-level merging, shared undo or offline queue surviving a closed tab. Leave the tab open during a disconnect. Copy any unsent work before reloading.

**Access.** The server binds to loopback. Keep the link private. The key stays in the URL fragment and is sent as a bearer header on API calls. Anyone with the full link and network access can read, edit and export the draft and request a snapshot. Names are self-selected. No invitations are sent automatically. Room clients cannot browse saved versions, restore, import a new script or trigger global undo. Restart the room to revoke the shared key. Do not expose this development server directly to the internet.

## Backups and cloud folders

**Backups → Back up now** writes a named MMX version. The dialog shows the host folder, date, size and short identifier. **Restore selected** verifies the chosen file's SHA-256, snapshots the current draft, then opens the selected version in memory. An invalid file or failed safety copy stops the restore. Export the restored draft with a fresh name. The host can also open a snapshot as an ordinary MMX.

By default, manual versions are in `.slugline-versions` under the recovery directory, typically beside an opened MMX or in the launch directory. Rooms enable automatic versions. For automatic versions in either mode, choose a dedicated folder when starting the host.

```sh
python3 moviemaster.py web draft.mmx --backup-dir "$HOME/Screenplay Backups/Night Bus"
```

For cloud copies use a local directory already synced by your chosen provider. Add `--room` to the same command for a writing session. Use one folder per project. Only start one host per room. Syncing files alone does not provide collaborative editing.

- The host saves changed drafts approximately once a minute and on orderly server shutdown. Explicit backups write a new snapshot immediately. A crash can lose changes since the last completed write.
- Temporary files are flushed before rename. Versions have unique UTC names and are never automatically pruned. Keep available space under review. Existing Save and single-slot recovery still operate separately in solo mode.
- MMX files are plain JSON. The app supplies no cloud login, upload receipt, encryption, or remote retention guarantee. Check the provider's sync indicator and test a restore from a second device. A checksum detects corruption, not deliberate replacement by someone with write access.
- If a provider renames a snapshot, use **Import** on a local copy. The version browser accepts only its original filename pattern. Room writers cannot restore host backups.
