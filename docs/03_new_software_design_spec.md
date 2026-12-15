# Movie Master Next — Complete Platform-Agnostic Software Design Specification

**Version:** 1.0  
**Scope:** Platform-agnostic functional, architectural, UX/TUI/GUI, pagination, production-suite, and verification specification for a new screenwriting application inspired by **Movie Master** (DOS v3.09/v4.04 & Windows v5.x) and informed by the code review of `Bubliska/movie-master`.

---

## 1. Product Philosophy & Design Pillars

1. **Zero-Latency Keyboard-First Drafting:** Every screenplay element, navigation jump, autocomplete, and menu action is reachable without touching a mouse, preserving DOS Movie Master's `F1`–`F10` muscle memory.
2. **Offline-First & Crash-Safe:** Zero cloud requirement, zero telemetry, zero accounts. Every save uses atomic `.TMP` → `.OLD` → `.BAK` transactions with automatic crash recovery.
3. **Hollywood-Grade Production Engine:** Moves beyond simple drafting to deliver a complete shooting-script suite (locked scene numbers, locked A/B pages, colored revision sets with `*` change bars, dual dialogue, breakdown sheets, and production reports).
4. **Full Legacy `.SCR` Interoperability:** First-class round-trip read/write for DOS v3.x/v4.x `.SCR` (including `.PPG` multi-file projects) and Windows v5.x `.SCR`, alongside native `.mmx`, Fountain, Final Draft `.FDX`, and Courier Prime PDF.
5. **Toggleable "DOS Ritual Mode":** Honors Eric Roth's famous workflow as an explicit, optional mode — monochrome CRT aesthetic, zero-chrome 80-column viewport, and optional 30–40 page act-segment boundaries.

---

## 2. System Architecture (Platform-Agnostic Core)

The application **MUST** be split into a headless, deterministic **Core Engine** (usable by a TUI, native GUI, or offline PWA) and thin **Presentation / IO Adapters**:

```text
+-------------------------------------------------------------------+
|                     Presentation Adapter Layer                    |
|   [ Terminal TUI (80x25+) ]  [ Native GUI ]  [ Offline Web PWA ]  |
+---------------------------------+---------------------------------+
                                  | Commands / Viewport Diffs
+---------------------------------v---------------------------------+
|                      Headless Core Engine                         |
|  +------------------+  +-------------------+  +----------------+  |
|  | Document AST     |  | Incremental       |  | Production &   |  |
|  | & Patch Undo     |  | Pagination Engine |  | Revision Suite |  |
|  +------------------+  +-------------------+  +----------------+  |
|  +------------------+  +-------------------+  +----------------+  |
|  | Element State    |  | Autocomplete &    |  | Breakdown &    |  |
|  | Machine & Macros |  | Roles Registry    |  | Report Engine  |  |
|  +------------------+  +-------------------+  +----------------+  |
+---------------------------------+---------------------------------+
                                  | Serialization Traits
+---------------------------------v---------------------------------+
|                     Format & Storage Layer                        |
|  [.mmx Atomic I/O] [.SCR v3/v4/v5 + .PPG] [.FDX] [Fountain] [PDF] |
+-------------------------------------------------------------------+
```

### 2.1 Core Data Model
* **Document:** Ordered sequence of `Block` nodes (UTF-8 styled text runs), `Meta` (Title Page fields + format preset + Ritual Mode config), `SceneLockRegistry`, `PageLockTable`, `RevisionConfig`, `RolesTable`, `MacroTable`, `Segments[]`, and optional `LegacySCRContext`.
* **Element Types (8 Core Types):**
  1. `SCENE` (Slugline / Scene Heading — rendered uppercase, stored case-preserved)
  2. `ACTION` (Description / Action)
  3. `CHARACTER` (Character Cue — rendered uppercase, stored case-preserved)
  4. `PAREN` (Parenthetical — auto-wrapped in `(...)`)
  5. `DIALOGUE` (Spoken Dialogue)
  6. `TRANSITION` (Right-aligned — rendered uppercase, stored case-preserved)
  7. `SHOT` (Left-aligned camera/angle cue — v4.x extension, rendered uppercase)
  8. `GENERAL` (Unformatted / Lyrics / Centered / Notes)
* **Case-Preserving Storage Rule:** Inherited from `Bubliska/movie-master` — `SCENE`, `CHARACTER`, `TRANSITION`, and `SHOT` store the writer's exact typed casing and apply locale-aware Unicode uppercasing only at render, search, and export time. Cycling a paragraph through element types with `Tab` never destroys original capitalization.
* **Undo/Redo Engine:** Command/patch-based history (`InsertText`, `DeleteRange`, `SplitBlock`, `MergeBlock`, `SetType`, `MoveScene`, `LockScenes`, `SetRevision`, etc.) with automatic 2-second typing-coalescing, unlimited undo depth (memory-bounded only by configurable ceiling, e.g., 256 MB), and full cursor/selection restoration.
* **Atomic Save & Auto-Recovery:**
  * Every save writes to `<file>.TMP`, `fsync`s, renames existing `<file>` → `<file>.OLD`, renames `<file>.TMP` → `<file>`, and rotates `<file>.OLD` → `<file>.BAK`.
  * Refuses to clobber pre-existing `.TMP`/`.OLD` crash leftovers; surfaces a recovery dialog on launch.
  * Auto-recovery snapshot written every 60 seconds (configurable) to a dedicated recovery directory when the document hash is dirty.

---

## 3. Platform-Agnostic UI/UX & Command Specification

### 3.1 Screen Grammar (TUI & GUI)
Both TUI and GUI adapters implement the same 5-zone spatial grammar derived directly from DOS Movie Master v3.09:

```text
+------------------------------------------------------------------------------+
| File  Edit  eLement  Column  fInd  Roles  forMat  Scenes  Production  Help   |  Zone 1: Top Menu Bar
+==============================================================================+
|  [Left Margin: Scene #]    [60-col Script Canvas]    [Right: Scene # & *]    |  Zone 2: Script Viewport
|                                                                              |  (21+ rows; scrollable;
|                                                                              |   page-break dividers)
+------------------------------------------------------------------------------+
| 1SLUG 2ACTN 3CHAR 4PARN 5DIAL 6TRNS 7INS/OT 8SEL 9MENU 10SAVE                |  Zone 3: Function Key Strip
+------------------------------------------------------------------------------+
| File:DUNE.MMX*  Pg:14/112 (14A)  Sc:28L  Seg:1/3 (14/40)  Rev:Blue  INS      |  Zone 4: Status Bar
+------------------------------------------------------------------------------+
```
*(Zone 5: Modal Overlays — Help, Scene List, Index Cards, File Browser, Print/Paginate Scope Dialog, Breakdown Sheet — appear centered over Zone 2 and dismiss with `Esc`.)*

### 3.2 Complete Keyboard & Command Map

#### Element Entry & Switching (DOS Movie Master Faithful)
| Key | Action | Behavior Rule |
| :--- | :--- | :--- |
| `F1` | **Slugline (`SCENE`)** | If current block is empty, converts it to `SCENE`; otherwise splits/inserts a new `SCENE` block at cursor. |
| `F2` | **Action (`ACTION`)** | Same insert-or-convert rule for `ACTION`. |
| `F3` | **Character (`CHARACTER`)** | Same insert-or-convert rule for `CHARACTER`; triggers Role autocomplete on first letter. |
| `F4` | **Parenthetical (`PAREN`)** | Same insert-or-convert rule for `PAREN`; auto-inserts `()` and places cursor inside. |
| `F5` | **Dialogue (`DIALOGUE`)** | Same insert-or-convert rule for `DIALOGUE`. |
| `F6` | **Transition (`TRANSITION`)** | Same insert-or-convert rule for `TRANSITION`. |
| `Ctrl+Shift+1..8` | **Convert Current Block** | Converts current block's type in-place without splitting (including `SHOT` = `7`, `GENERAL` = `8`). |
| `Tab` | **Smart Complete / Next Type** | If an inline autocomplete suggestion is active (`SCENE` or `CHARACTER` prefix), accepts it. Otherwise cycles element type forward (`ACTION` → `CHARACTER` → `PAREN` → `DIALOGUE` → `TRANSITION` → `SCENE`). |
| `Shift+Tab` | **Previous Type** | Cycles element type backward. |
| `Enter` | **Smart Newline (`Easytype™`)** | Follows Hollywood element flow: `SCENE` → `ACTION`; `CHARACTER` → `DIALOGUE`; `PAREN` → `DIALOGUE`; `DIALOGUE` → `ACTION`; `TRANSITION` → `SCENE`; empty non-`ACTION` block → converts to `ACTION`. |
| `Ctrl+Enter` | **Add Element Menu** | Opens quick element picker at cursor. |
| `Ctrl+D` | **Toggle Dual Dialogue** | Pairs current `CHARACTER`+`DIALOGUE` block with the immediately preceding `CHARACTER`+`DIALOGUE` block into a side-by-side Dual Dialogue group. |

#### Editing, Selection & System Keys
| Key | Action |
| :--- | :--- |
| `F7` | Toggle Insert (`INS`) / Overtype (`OT`) mode |
| `F8` | Toggle Anchor Selection (`SELECT`) mode (DOS-style mark without holding Shift) |
| `F9` / `Esc` | Open/close Top Menu Bar (or cancel active selection/modal) |
| `F10` / `Ctrl+S` | Save (`Ctrl+Shift+S` = Save As) |
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | Toggle inline **Bold** / *Italic* / <u>Underline</u> on selection or at cursor |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo |
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | Copy / Cut / Paste (preserves element types internally; parses Fountain/plain text from OS clipboard) |
| `Ctrl+F` / `Ctrl+G` / `Ctrl+H` | Find / Find Next / Replace (with scope: Current Segment, Forward, Global) |
| `Alt+1..0` / `Alt+<letter>` | Jump directly to Top Menu Bar item (`F` File, `E` Edit, `L` eLement, `C` Column, `I` fInd, `R` Roles, `M` forMat, `S` Scenes, `P` Production, `H` Help, `X` eXit) |
| `Ctrl+Shift+R` | Toggle **DOS Ritual Mode** |

### 3.3 Top Menu Tree
1. **File (`F`):** New, Open (`.mmx`/`.SCR`/`.PPG`/`.FDX`/`.SEN`), Import Fountain, Save, Save As, Export (PDF, `.FDX`, Fountain, DOS `.SCR` v3/v4 + `.PPG`, Win `.SCR` v5, Plain Text), Print/Paginate (with Current / Forward / Global scope), Exit.
2. **Edit (`E`):** Undo, Redo, Cut, Copy, Paste, Select All, Insert Macro, Manage Macros (`.MAC`).
3. **eLement (`L`):** Slugline, Action, Character, Parenthetical, Dialogue, Transition, Shot, General, Change Current Type.
4. **Column (`C`):** Toggle Dual Dialogue, Swap Left/Right Dual Columns, Split Dual Dialogue.
5. **fInd (`I`):** Find, Find Next, Replace, Go to Page, Go to Scene.
6. **Roles (`R`):** Character Role List (add/rename/merge/delete), Global Character Rename (updates all `CHARACTER` cues and optionally `ACTION` mentions), Autocomplete Settings.
7. **forMat (`M`):** Format Presets (Film Production, Film Submission, Sitcom Production, Sitcom Submission, Stage Play), Custom Element Margins, Title Page Editor, Header/Footer & Page Numbering, **Toggle DOS Ritual Mode**.
8. **Scenes (`S`):** Scene List & Navigator, Index Card / Scene Shuffle View, Show/Hide Scene Numbers, Lock/Unlock Scene Numbers, Insert Omitted Scene (`OMITTED`), Act Segments Manager.
9. **Production (`P`):** Lock/Unlock Pages (A/B Pages), Revision Mode & Revision Sets (colors/marks/dates), Clear Revision Marks (Current/Forward/Global), Scene Breakdown Sheet, Production Reports (Scene Report, Character/Dialogue Report, Cast/DOOD Report, Location Report, Revision Report).
10. **Help (`H`):** Quick Start Key Reference, DOS Movie Master Command Cheatsheet, About.

### 3.4 Toggleable "DOS Ritual Mode" (Eric Roth Mode)
Toggled via `Format → DOS Ritual Mode` or `Ctrl+Shift+R`:
* **Visual Transformation:** Switches immediately to monochrome CRT palette (white/amber/green phosphor on pure black, configurable), steady inverse-block cursor, strict 80-column viewport, zero floating toolbars or sidebars.
* **Optional 30–40 Page Act-Segment Cap:**
  * User configures `segmentPageCap` (default `40`, range `20–50`) and enforcement mode:
    * **Soft Cap (Default):** Status bar shows `Seg:1/3 (38/40)` and pulses a subtle warning at page 40, prompting a one-key `New Act Segment` split (`Alt+N`).
    * **Hard Cap (Strict Roth Mode):** At page 40, blocks new paragraphs until the writer starts the next segment (up to 16 segments, mirroring DOS Movie Master's exact memory ceiling!).
  * Segments map 1:1 to `.SCR` files + `.PPG` manifest on DOS export, while remaining seamlessly viewable as one unified screenplay when Ritual Mode is off.
* **Offline Focus Lock:** Disables any optional external integrations or notifications while active.

---

## 4. Hollywood Pagination & Layout Engine

Pagination **MUST** be incremental (re-paginating only from the earliest dirty block forward until page breaks stabilize) and deterministic across screen preview and PDF export.

### 4.1 Standard Film Production Page Geometry (US Letter, 12pt Courier Prime, 10 CPI, 6 LPI)
* **Page Size:** 8.5" × 11.0" (612 × 792 pt); A4 supported via format preset.
* **Margins:** Top 1.0", Bottom 1.0" (54–55 body lines/page), Left 1.5" (binding), Right 1.0" (60 characters wide).
* **Element Column Geometry (measured in 10-pitch characters from Left Margin `1.5"`):**

| Element | Left Indent | Max Width | Blank Lines Before | Case |
| :--- | :---: | :---: | :---: | :--- |
| `SCENE` (Slugline) | 0 (`1.5"`) | 60 (`7.5"`) | 2 (or 1 configurable) | UPPER |
| `ACTION` | 0 (`1.5"`) | 60 (`7.5"`) | 1 | As typed |
| `CHARACTER` | 22 (`3.7"`) | 38 (`7.5"`) | 1 | UPPER |
| `PAREN` | 16 (`3.1"`) | 25 (`5.6"`) | 0 | As typed |
| `DIALOGUE` | 10 (`2.5"`) | 35 (`6.0"`) | 0 | As typed |
| `TRANSITION` | Right-aligned | 16 (`7.5"` right) | 1 | UPPER |
| `DUAL_LEFT` (Char / Dial / Paren) | 10 / 0 / 4 | 18 / 28 / 20 | 1 / 0 / 0 | UPPER / As typed |
| `DUAL_RIGHT` (Char / Dial / Paren) | 42 / 32 / 36 | 18 / 28 / 20 | 1 / 0 / 0 | UPPER / As typed |

### 4.2 Mandatory Hollywood Page-Break Rules
1. **Slugline Widow Prevention:** A `SCENE` heading **MUST NOT** sit alone on the last 2 lines of a page; push it with its following block to the next page.
2. **Character Widow Prevention:** A `CHARACTER` cue (and any immediately following `PAREN`) **MUST** stay attached to at least 2 lines of `DIALOGUE`; if it doesn't fit, push the entire cue to the next page.
3. **Dialogue Splits — `(MORE)` and `(CONT'D)`:**
   * If a dialogue block exceeds remaining space on a page (and at least 2 lines fit before the break):
     * Split cleanly at a sentence boundary if possible (never mid-word).
     * Emit `(MORE)` centered under the dialogue column on the final line of the page.
     * At the top of the next page, synthesize `<CHARACTER NAME> (CONT'D)` and continue the dialogue.
   * **Same-Speaker Continuation:** If a `CHARACTER` speaks again in the same scene separated only by `ACTION`, optionally auto-append `(CONT'D)` (configurable toggle).
4. **Scene Continuations (Production Preset):** When a scene crosses a page boundary, optionally emit `(CONTINUED)` at bottom-right and `CONTINUED:` (or `CONTINUED: (2)`) at top-left.
5. **Dual Dialogue Rendering:** Left and right dialogue blocks render side-by-side starting on the exact same vertical line; total height equals `max(height(left), height(right))`. Never split a Dual Dialogue group across pages unless its height exceeds a full page.

---

## 5. Full Shooting-Script & Production Suite

### 5.1 Locked Scene Numbers
* Uses the append-only `SceneNumber { id, base, suffix, deleted }` registry proven in `Bubliska/movie-master`:
  * **Locking:** Assigns `1, 2, 3...` sequentially to all `SCENE` blocks and turns on left-and-right margin scene number printing.
  * **Inserting between locked scenes:** Between `11` and `12` → `11A`, then `11B`, ... `11Z`, `11AA`. Before scene `1` → `0A`, `0B`. After last scene → `max(base) + 1`.
  * **Deleting a locked scene:** Marks `deleted = true` in registry (number is **never reused**) and optionally leaves an `OMITTED` placeholder (`12  OMITTED  12`) per Hollywood convention.
  * **Moving a locked scene:** Retains its original locked number unless explicitly unlocked/renumbered.

### 5.2 Locked A/B Pages
* When **Lock Pages** is enabled:
  * Existing page breaks become fixed anchors (`Page 1`, `Page 2`, ... `Page N`).
  * **Overflow:** Adding text to locked Page `14` does **not** ripple into Page `15`; instead, overflow spawns **Page `14A`** (then `14B`, `14C`...) with `(CONTINUED)` / `CONTINUED:` markers automatically adjusted.
  * **Underflow:** Deleting text from locked Page `14` leaves short space at the bottom of Page `14` (never pulling Page `15` up). Deleting an entire locked page marks it `14. OMITTED`.

### 5.3 Colored Revision Sets & Change Bars
* Supports Hollywood's standard 10-color revision sequence (fully customizable):
  `White` → `Blue` → `Pink` → `Yellow` → `Green` → `Goldenrod` → `Buff` → `Salmon` → `Cherry` → `Tan` → `2nd White`...
* **Active Revision Tracking:** When Revision Mode is active, any edited or newly inserted line is tagged with `activeSetId`, displaying the set's revision mark (default `*`, customizable per set) in the right margin (column 78).
* **Revision Header:** Running header on revised pages displays `<Revision Name> (<Date>)  <Page #>.`.
* **Revision Printing & Export:**
  * Export **Full Script** or **Revised Pages Only** (filtered by active set or selected sets).
  * Optional **Colored Page Background Tint** in PDF export (for digital distribution matching physical colored paper) or clean white for printing onto pre-colored stock.
* **Clear Revision Marks:** Supports DOS-style 3-tier scope (**Current Segment / Page**, **Forward**, **Global**).

### 5.4 Breakdown Sheets & Production Reports
Every `SCENE` block carries an extensible `Breakdown` dictionary with standard industry categories:
* **Categories:** Cast (auto-populated from `CHARACTER` cues in the scene), Extras/Atmosphere, Stunts, Vehicles, Props, Wardrobe, Makeup/Hair, Special Effects (SFX), Visual Effects (VFX), Sound/Music, Animals, Set Dressing, Special Equipment, Notes.
* **Built-In Reports** (viewable in-app, exportable to PDF, CSV, and Plain Text; filterable by Current / Forward / Global scope):
  1. **Scene Report:** Scene #, INT/EXT, Location, Day/Night, Page #, Page Length (in **1/8ths of a page** — e.g., `2 3/8`), Cast IDs, Synopsis.
  2. **Character / Dialogue Report:** Speaking characters sorted by line count, word count, scene count, and speaking-scene list.
  3. **Cast / Day-Out-of-Days (DOOD) Matrix:** Scene-by-scene grid showing which characters appear in each scene.
  4. **Location Report:** Grouped by unique location (INT/EXT + Time of Day) with total page eighths per location.
  5. **Revision Report:** List of all revised pages (e.g., `14, 14A, 22, 47`) and active revision set summary.

---

## 6. Verification & Acceptance Test Matrix

Any implementation of this specification **MUST** pass the following automated test suites before release:

| Suite | Test Cases | Pass Criterion |
| :--- | :--- | :--- |
| **1. Legacy `.SCR` Round-Trip** | Parse & re-export `TEST3-1.SCR` (v3.09), `SEQ01`–`SEQ04.SCR` (v3.09), `COVER.SCR` (v3.05), `DRAC2.SCR` (v4.00), `TEST.SCR` (v4.04), `Drac1-v5.scr` (v5.0), `MM5-lorem.scr` (v5.0). | Zero data loss on semantic elements & Role tables; re-exported DOS `.SCR` opens cleanly in DOSBox Movie Master v3.09/v4.04; Scriptware `.SCR` cleanly rejected with informative error. |
| **2. Modern Interop** | Round-trip Fountain (`.fountain`) and Final Draft (`.FDX`) with inline bold/italic/underline, Dual Dialogue (`^`), locked scene numbers (`#11A#`), and colored revisions. | Full structural & styling fidelity; transactional rollback on malformed UTF-8 or corrupt XML. |
| **3. Pagination Conformance** | 120-page stress script with long monologues, dual dialogue, locked A/B pages, and widow/orphan edge cases. | Exact 54-line body budget; `(MORE)`/`(CONT'D)` properly synthesized; no orphaned sluglines or character cues; incremental re-layout `< 5 ms` per keystroke. |
| **4. Production Locking** | Lock scenes → insert between `11` and `12` (`11A`), before `1` (`0A`), delete `11A`, insert again (`11B` — never reuses `11A`); lock pages → overflow `14` → `14A`. | 100% conformance with Hollywood locking rules; persists across `.mmx`, `.FDX`, and PDF. |
| **5. Crash Safety & Ritual Mode** | Simulate power loss during save (leftover `.TMP`/`.OLD`); trigger 60s auto-recovery; test Ritual Mode 40-page soft & hard caps + `.PPG` multi-file export. | Original file never corrupted; recovery prompt restores exact dirty state; Ritual Mode splits cleanly into `<= 16` `.SCR` segments + `.PPG`. |
| **6. Keyboard Ergonomics** | Automated key-event replay covering `F1`–`F10`, `Tab` autocomplete/cycling, `F7` Ins/OT, `F8` anchor select, `Ctrl+D` dual dialogue, and case-preserving element conversion. | 100% mouse-free completion of drafting, editing, locking, and exporting workflows. |
