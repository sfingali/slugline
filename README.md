# Slugline

A zero-dependency, offline-first screenwriting engine, interactive curses TUI, and local Web/CRT GUI — built from the Movie Master specification (`01_software_and_code_review.md`, `02_file_format_spec.md`, `03_new_software_design_spec.md`).

## Writing in parallel

Try the included two-column scene from the repository root with Python 3.10 or later.

```sh
python3 moviemaster.py web examples/Night-Bus.mmx
```

- **Split screen** adds a second image to a paragraph, pairs existing action, or converts a scene or screenplay. **Cmd/Ctrl + Enter** adds a new sync beat. The terminal has the same commands under **Column**. See the [design, research and sample](docs/04_split_screen.md).
- **Display** offers four scaled DOS surfaces and six writing views alongside the original three CRT choices. Try Beat focus with the sample scene.
- **Backups** saves and restores MMX versions. Pass `--backup-dir` with a local or synced folder for automatic copies.
- **Co-writing** starts with `python3 moviemaster.py web examples/Night-Bus.mmx --room`. The host prints a private link. Other computers need a private tunnel. See [displays, room setup and recovery](docs/05_displays_and_workflows.md).
- Read the [engineering audit and validation notes](docs/06_audit.md) before production use.

## Capabilities

1. **Full 10-Menu Interactive TUI (`slugline edit`)**
   - DOS Movie Master pull-down Top Menu Bar (`File`, `Edit`, `eLement`, `Column`, `fInd`, `Roles`, `forMat`, `Scenes`, `Production`, `Help`) navigated with `F9`/`Esc`, arrow keys, Enter, and mnemonic hotkeys.
   - Interactive modals for **Scene List & Index-Card Shuffle** (jump, reorder, omit, lock/unlock), **File Browser** (open/save/export), **Breakdown Sheet Editor**, **Revision Set Manager**, **Find & Replace**, and **DOS Ritual Mode** (40-page act cap + CRT phosphor themes: `mono-white`, `crt-amber`, `crt-green`).
2. **Offline Local Web / CRT GUI (`slugline web`)**
   - 100% offline, zero-CDN local browser interface served by Python's stdlib `http.server`.
   - Crisp Courier screenplay page view with live page-break dividers, locked left/right scene numbers, side-by-side Dual Dialogue, colored revision page tints, right-margin `*` change bars, drag-and-drop import (`.SCR` v3/v4/v5, `.FDX`, Fountain, `.SEN`, `.mmx`), live export, production reports drawer, and one-click **DOS Ritual Mode** CRT toggle.
3. **Studio-Grade Embedded Courier Prime Unicode PDF**
   - Pure-Python TrueType `cmap` + `/ToUnicode` CMap embedding of `CourierPrime-Regular.ttf` (Type0 / CIDFontType2, `Identity-H`), enabling full selectable Unicode text (accented Latin, Turkish `İ/ı/ğ/ş`, Cyrillic, smart quotes, em-dashes) alongside Title Page, locked scene/page numbers, `*` change bars, revision page tints, Dual Dialogue, and `(MORE)`/`(CONT'D)` continuations.
4. **Global `slugline` CLI**
   - Runnable from any directory on macOS via `slugline` (`edit`, `web`, `inspect`, `convert`, `report`), with zero external runtime dependencies.

## DOS Ritual Mode CRT Simulator (Web GUI / Slugline.app)

The display selector includes these original CRT modes alongside the [ten additional views](docs/05_displays_and_workflows.md).

* **CRT: OFF** — flat, razor-sharp monochrome with no optical effects.
* **CRT: SUBTLE** — warm lifted black level, soft phosphor glow, faint raster and gentle vignette, tuned for long sessions.
* **CRT: 1988 VGA** — a 720×400 text-mode monitor: the IBM VGA 9×16 font on an exact device-pixel grid (scaled 1×, 1.5×, 2×… to fit the window), beam-profile scanlines inside every font pixel, aperture grille, phosphor bloom and halation tuned per phosphor (P4 white, P3 amber `#FFB000`, P39 green `#33FF66`), curved recessed glass in a bezel, double-line DOS page windows, an inverse-video block cursor with phosphor-decay blink, a `File: Page: Line: Col: INS` status line and the 80-column `1SLUG 2ACTN …` key strip.

`HUM:ON/OFF` adds an optional, very faint 60 Hz roll bar (disabled under *Reduce Motion*). All optical layers are `pointer-events: none`; the editable text is never transformed, so clicking, selection and typing behave exactly as in the other modes.

### Font credit

1988 VGA mode embeds **WebPlus IBM VGA 9x16** from *The Ultimate Oldschool PC Font Pack* by VileR (https://int10h.org/oldschool-pc-fonts/), licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The font is embedded unmodified; its licence is in `mm_next/fonts/LICENSE-OldschoolPCFontPack-CC-BY-SA-4.0.TXT`.

## Quick Start

```bash
# Launch the interactive 10-menu curses TUI
slugline edit
slugline edit path/to/script.SCR

# Launch the offline Web / CRT GUI (opens browser automatically)
slugline web
slugline web path/to/script.mmx --host 127.0.0.1 --port 8765
slugline web --no-browser

# Inspect any screenplay file (auto-detects magic bytes)
slugline inspect path/to/script.SCR

# Convert between formats (DOS v3/v4 .SCR, .PPG, Win v5 .SCR, .FDX, Fountain, .mmx, PDF)
slugline convert script.SCR script.pdf
slugline convert script.fountain script.fdx
slugline convert script.mmx SCRIPT.PPG --format ppg
slugline convert script.mmx revised.pdf --revised-only --tint

# Generate Hollywood production reports (Scene w/ 1/8ths, Character, Cast/DOOD, Location, Revision)
slugline report script.mmx --kind scene
slugline report script.mmx --kind dood
slugline report script.mmx --kind scene --csv

# Run the full test suite
python3 -m unittest discover -s tests -v
```

*(You can also run directly from the repository root with `python3 moviemaster.py ...`.)*

## TUI Keybindings (DOS Movie Master Ergonomics)

* `F1`–`F6`: Slugline, Action, Character, Parenthetical, Dialogue, Transition (convert empty block or insert new)
* `F7`: Insert (`INS`) / Overtype (`OT`) · `F8`: Anchor Select · `F9`/`Esc`: Pull-down Top Menu Bar
* `F10`/`Ctrl+S`: Atomic Save · `Tab`/`Shift+Tab`: Autocomplete Role/Slugline or cycle element type
* `Ctrl+D`: Toggle Dual Dialogue · `Ctrl+L`: Lock/Unlock Scene Numbers · `Ctrl+R`: Toggle **DOS Ritual Mode** (40pp Act Cap + CRT) · `Ctrl+P`: Scene Report · `Ctrl+Z`/`Ctrl+Y`: Undo/Redo · `Ctrl+Q`: Quit
