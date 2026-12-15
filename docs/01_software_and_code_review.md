# Movie Master — Comprehensive Software & Code Review

**Scope:** Original MS-DOS Movie Master (v3.09 / v4.04), Windows Movie Master (v5.0 / v5.1), and the modern open-source C99 recreation `Bubliska/movie-master` (v0.4.5).  
**Purpose:** Establish a complete technical, ergonomic, and architectural baseline to design a next-generation, platform-agnostic screenwriting application that preserves the speed and ritual of DOS Movie Master while delivering modern UTF-8 internals, full shooting-script production features, and round-trip `.SCR` compatibility.

---

## 1. Executive Summary & Lineage

| Attribute | DOS Movie Master (v3.09 / v4.04) | Windows Movie Master (v5.0 / v5.1) | `Bubliska/movie-master` (v0.4.5) |
| :--- | :--- | :--- | :--- |
| **Era & Authors** | 1987–1992 · Adam Greissman, Ann Tuck / Ann Rodriguez, Nick Southwell (Comprehensive Video Supply) | 1996 · Ballistic Software, Inc. (Comprehensive / Hollywood Cinema Software) | 2025–2026 · Open-source C99 (Bubliska) |
| **Platform** | 16-bit MS-DOS (80×25 text mode) | 32-bit Windows 95/NT & Classic Mac | MS-DOS (DJGPP), Win32 Console, macOS (bundled DOSBox-X + `launcher.m`) |
| **Core Architecture** | Custom DOS text engine; 16-file segmented script model (~30–40 pages/file) | MFC/Win32 GUI built on **Sub Systems TE Edit Control** (`TeCfMt`); single-file MDI | Single-file in-memory `Para[]` array; 80×25 cell buffer; CP857 internal encoding |
| **Native Format** | Binary `.SCR` + `.PPG`/`.MAC`/`.MGN`/`.PLY`/`.DEF` sidecars | Text + `=-TeCfMt` binary footer `.SCR` | Line-oriented TSV `.SEN` (`MOVIEMASTER 1/2`) |
| **Production Suite** | Dual dialogue, B-pages/B-scenes, breakdowns, roles, macros, custom printers | Index cards, scene shuffle, revisions, production reports, 5 format templates | Locked scene numbers (`11A`/`0A`/`AA`), scene list/move/duplicate, PDF/TXT/Fountain |
| **Primary Strength** | Zero-latency keyboard-only drafting; strict distraction-free TUI; Hollywood-tested formatting | Full GUI production toolset without breaking DOS function-key muscle memory | Crash-safe atomic saves, clean scene-locking registry, zero-dependency Courier Prime PDF |
| **Primary Limitation** | 64 KB segment limit; no modern export/email; DOS-only hardware/emulation | Proprietary TE binary blobs; Windows 95/NT bitrot | CP857-only text; no `.SCR`/`.FDX`; no dual dialogue, `MORE`/`CONT'D`, A/B pages, revisions, or breakdowns |

---

## 2. Original MS-DOS Movie Master (v3.09 & v4.04)

### 2.1 Historical & Ergonomic Context
Designed by Adam Greissman to replace clunky general-purpose word processors (WordStar, Perfect Writer) in Hollywood, Movie Master saturated the late-1980s/early-1990s studio market (>10,000 units sold) and remains famously used by Oscar-winning screenwriter **Eric Roth** (*Forrest Gump*, *The Insider*, *Munich*, *Dune*, *Killers of the Flower Moon*).

Its enduring appeal comes from three tightly coupled design principles:
1. **Zero-Mouse, Modal-Free Drafting:** Every screenplay element is a single function key (`F1`–`F6`). Menu commands use mnemonic single-letter hotkeys.
2. **Cognitive Isolation:** An 80×25 monochrome/minimal-color text screen eliminates typography fiddling, notifications, and web distractions.
3. **Structural Memory Constraint:** Because 16-bit DOS conventional memory limited each `.SCR` file to roughly 30–40 pages, writers naturally segmented scripts into act-sized chunks (up to 16 files per script).

### 2.2 Text-Mode User Interface (80×25 TUI)
Verified directly from DOSBox captures of v3.09 (`MM309.png`, `MM3-FILES.png`, `MM3-Scripts.png`) and v4.04 (`MM404.png`):

```text
Row  0: File  Edit  eLement  Column  fInd  Roles  forMat  Print  mAcros  Help  eXit
Row  1: ════════════════════════════════════════════════════════════════════════════════
Rows 2–22: [Main 80×21 Script Viewport — white text on black; modal blue dialogs w/ cyan double-borders]
Row 23: 1SLUG   2ACTION 3CHAR   4PAREN  5DIALOG 6TRANS  7INS/OT 8SELECT 9OK     10SAVE
Row 24: File:TEST3-2    Page:     Line:     Col:                    INS CAPS
```

* **Top Menu Bar (Row 0):** 11 menus with capitalized accelerator letters:
  * `File` (`F`), `Edit` (`E`), `eLement` (`L`), `Column` (`C`), `fInd` (`I`), `Roles` (`R`), `forMat` (`M`), `Print` (`P`), `mAcros` (`A`), `Help` (`H`), `eXit` (`X`, highlighted red).
* **Function Key Strip (Row 23):** High-contrast inverse labels for `F1`–`F10`:
  * `F1 SLUG` · `F2 ACTION` · `F3 CHAR` · `F4 PAREN` · `F5 DIALOG` · `F6 TRANS` · `F7 INS/OT` (Insert/Overtype) · `F8 SELECT` (block mark) · `F9 OK` (confirm/menu) · `F10 SAVE`.
* **Status Line (Row 24):** Active filename, live `Page`, `Line`, `Col`, and keyboard toggles (`INS`/`OT`, `CAPS`).
* **Context Help Overlay:** Blue modal window with cyan double-line box-drawing border and its own sub-menu (`Script`, `Edit`, `Format`, `Print/Pag`, `Breakdowns`, `Keys`, `Misc`, `eXit`).

### 2.3 Six-File Project Architecture & Three-Tier Scope
Movie Master separated content from project-wide configuration across six file extensions:
* `.SCR` — Script segment file (1 to 16 segments per script).
* `.PPG` — **Printing/Pagination** project manifest containing the ordered *"Files in Script"* list plus pagination/print parameters.
* `.MAC` — Reusable text/command **Macro** library.
* `.MGN` — **Margin** preset tables (reused across projects: film, sitcom, stage).
* `.PLY` — **Page Layout** definitions (headers, footers, page numbering, top/bottom margins).
* `.DEF` — **Printer Definition** escape-code tables.

Operations in the **Print/Paginate** pop-up window (Printing, Exporting, Pagination, Script Breakdowns) operated across three explicit scopes:
* **Current:** Only the `.SCR` file currently loaded in memory.
* **Forward:** From the current `.SCR` file through the remaining files in the `.PPG` *"Files in Script"* list.
* **Global:** Across all files (up to 16) in the `.PPG` *"Files in Script"* list.

### 2.4 Core Utility & Production Capabilities
* **Easytype™ & Smart Autofill (`Roles`):** Character names were indexed in a per-script Role Table (embedded directly in the `.SCR` header). Typing 1–2 letters in a Character element auto-completed the character name.
* **Dual Dialogue (`Column`):** Supported side-by-side simultaneous dialogue via dedicated Left-Column and Right-Column margin triples (`Dual-Left Char/Dial/Paren` and `Dual-Right Char/Dial/Paren`), directly verified in the v3.09 `.SCR` binary header.
* **Production Revisions:** Supported A/B pages, B-scenes (locked scene numbering), custom headers/footers, and script breakdowns.
* **v3.09 → v4.04 Evolution:** Retained the 16-file limit and core `.SCR` structure, expanding the element margin table from 12 × 3-byte records (v3.09) to 14 × 4-byte records (v4.04, adding an element flags byte and two additional element definitions).

---

## 3. Windows Movie Master (v5.0 / v5.1, 1996)

After Adam Greissman departed Comprehensive Video Supply in 1991, Ballistic Software rebuilt Movie Master from scratch for Windows 95/NT and Classic Macintosh (released October 1996).

### 3.1 Architectural Shift
Binary inspection of `Drac1-v5.scr`, `MM5-s01.scr`, and `MM5-lorem.scr` reveals that v5.0 was built on top of **Sub Systems TE Edit Control** (identifiable by the `~`!@#$%^&*()-+|=-TeCfMt` binary footer marker, `"Default Paragraph Font"`, `"Normal"`, and IEEE-754 double-precision inch measurements).

### 3.2 Feature Additions Documented in `MMv5-DOS.pdf`
* **Single-File & MDI:** Removed the 16-file / 40-page DOS boundary; allowed an entire screenplay in one `.SCR` file and multiple scripts open simultaneously.
* **Preserved DOS Ergonomics:** Kept DOS Function Keys and `Easytype™` entry intact (except OS-reserved keys like `Ctrl+F4`).
* **GUI & Structural Tools:** Toolbar shortcuts, zoomable viewport, Print Preview, **Index Cards**, **Scene Shuffle**, **Auto Save**, and Context-Sensitive Help (`Find+™`).
* **Five Built-in Format Templates:** Film Production, Film Submission, Sitcom Production, Sitcom Submission, and Stage Play — customizable via *Edit Script Format*.
* **Production & Interop:** User-friendly **Production Reports** and **Revision Modes**, enhanced copy/paste with Microsoft Word, and native importers for **Scriptware** and **ScriptThing**.

---

## 4. `Bubliska/movie-master` (v0.4.5) — Full Source Code Review

The open-source C99 codebase comprises ~1,400 lines of core C across 9 modules (`moviemst.h`, `core.c`, `scenes.c`, `fountain.c`, `pdf.c`, `files.c`, `screen.c`, `keyboard.c`, `main.c`) plus an Objective-C macOS wrapper (`launcher.m`).

### 4.1 Module-by-Module Analysis

#### Data Model & Editing Engine (`moviemst.h`, `core.c`)
* **Document Representation:** Dynamic array `Para *p` where each `Para` holds `{ int type; char *text; int scene_id; }`. Six fixed element types: `SCENE`, `ACTION`, `CHARACTER`, `DIALOGUE`, `PAREN`, `TRANSITION`.
* **Hard Limits:** `MAX_PARAS = 16384`, `MAX_TEXT = 8190` bytes/paragraph, `MAX_SCENE_LABELS = 65536`, `title`/`author` capped at 127 bytes.
* **Case-Preserving Formatting (`element_char`):** Uppercasing for `SCENE`, `CHARACTER`, and `TRANSITION` is applied *purely at render/search/export time*, preserving the writer's underlying mixed-case text if they later convert an element type (`Tab` cycling through types doesn't destroy casing). **Verdict: Excellent design pattern — adopt in our new spec.**
* **Undo/Redo (`History`):** Full deep-clone snapshots of `State` (entire `Doc` + cursor + selection) capped at 32 entries or 16 MB (`checkpoint()`). Simple and bug-free, though memory-heavy and coarse-grained for large scripts.
* **Atomic Crash-Safe Saving (`save_doc`):** Writes to `.TMP`, flushes/closes, renames target to `.OLD`, renames `.TMP` to target, rotates `.OLD` to `.BAK`. Explicitly refuses to overwrite leftover `.TMP`/`.OLD` files so interrupted transactions are never destroyed. Paired with 60-second auto-recovery to `KURTAR.SEN`. **Verdict: Gold-standard file safety — adopt and extend.**

#### Production Scene-Number Locking (`scenes.c`)
* Maintains an append-only registry `SceneNumber *numbers` (`{ int base, suffix; }`).
* **Never Reuses Deleted Numbers:** Deleted scenes remain in the registry, guaranteeing production stability.
* **Insertion Algorithm (`scene_assign`):**
  * Inserting between two locked scenes inherits the preceding scene's `base` and assigns `max_existing_suffix(base) + 1` (bijective base-26: `A..Z`, `AA..AZ`, etc.).
  * Inserting before the first scene uses `base = 0` (`0A`, `0B`).
  * Appending at the end assigns `max_base + 1` with `suffix = 0`.
* **Verdict: Clean, rock-solid production algorithm — adopt directly.**

#### Pagination & Layout (`core.c:190-202`)
* Fixed 54 lines/page, 60-char action width, fixed column indents: `SCENE`/`ACTION` (indent 0, width 60), `CHARACTER` (indent 22, width 38), `DIALOGUE` (indent 10, width 40), `PAREN` (indent 16, width 30), `TRANSITION` (right-aligned to col 60).
* Basic orphan check: if `SCENE` or `CHARACTER` starts within 3 lines of page bottom (`line + gap + 3 > 54`), push to next page.
* **Weaknesses:**
  * `rebuild()` recalculates the entire document layout on *every single keystroke* (`O(N)`).
  * No `(MORE)` / `(CONT'D)` dialogue break synthesis when dialogue crosses a page boundary.
  * No `(CONTINUED)` / `CONTINUED:` scene-break headers/footers.
  * No Dual Dialogue column layout.
  * No A/B page locking.

#### UI, Keyboard & Platform Layer (`main.c`, `screen.c`, `keyboard.c`, `files.c`, `launcher.m`)
* **Display:** Fixed 80×25 character cell array (`pixels[80*25*2]`), monochrome VGA attributes (`0x07` normal, `0x70` inverse), steady software inverse-block cursor (avoids VGA blink bit 7).
* **Key Ergonomics:** Mirrors DOS Movie Master `F1`–`F6` (insert new element or convert empty element), `F7` Ins/Overtype, `F8` Select toggle, `F9`/`Esc` Menus, `F10`/`Ctrl+S` Save, `Tab` autocomplete (searches backward for matching `SCENE`/`CHARACTER` prefix) or cycle element type, `Shift+Tab` reverse cycle, `Ctrl+Enter` Add Element popup.
* **Encoding Bottleneck:** Internal text is 8-bit **CP857** (Turkish DOS codepage). UTF-8 is decoded to CP857 on import and re-encoded on export, rejecting any character outside CP857 (Cyrillic, Arabic, CJK, Greek, emoji, currency symbols).
* **macOS Architecture:** Does not run natively on macOS; instead `launcher.m` launches a bundled **DOSBox-X** running `MOVIEMST.EXE` and communicates with macOS's native file chooser via polling `REQUEST.TXT`/`RESPONSE.TXT` files in a bridge directory (`MMMAC`).

#### Fountain Importer & PDF Exporter (`fountain.c`, `pdf.c`)
* **Fountain Import:** Transactional (parses into `Doc tmp`, replaces live doc only on full success), supports forced prefixes (`.`, `@`, `!`, `>`, `~`), title-page keys, `#11A#` locked scene numbers, strips notes (`[[...]]`) and boneyards (`/*...*/`), normalizes smart quotes/dashes. **Gaps:** Strips inline emphasis (`*italic*`, `**bold**`, `_underline_`), drops dual-dialogue `^` flag, drops synopsis/section headers, fails on non-CP857 UTF-8.
* **PDF Export:** Hand-crafted PDF 1.4 writer in 42 lines of C! Embeds `FONT.TTF` (Courier Prime) as a CIDFontType2 (`Identity-H`) with a generated `/ToUnicode` CMap so text is selectable/searchable. **Gaps:** No bold/italic/underline font variants, no revision marks (`*`), no colored revision page backgrounds, no headers/footers, no dual dialogue, no A/B page numbers.

---

## 5. Summary of Gaps to Close in the New Specification

| Domain | Legacy / Bubliska Gap | Requirement for New Software Spec |
| :--- | :--- | :--- |
| **Text Encoding** | ASCII (DOS) / Windows-1252 (v5) / CP857 (Bubliska) | Full **UTF-8 / Unicode** canonical storage with clean CP437/CP1252 transcoding for `.SCR` round-trip. |
| **Legacy Compatibility** | Bubliska has zero `.SCR` support | **Full round-trip read/write** for DOS v3.x/v4.x `.SCR` (plus `.PPG` multi-file projects) and Windows v5.x `.SCR`, alongside native JSON, Fountain, and Final Draft `.FDX`. |
| **Inline Styling** | None in Bubliska; printer codes in DOS | Full inline **bold, italic, underline** (and combinations) preserved across native, Fountain, `.FDX`, PDF, and `.SCR`. |
| **Pagination** | Basic 54-line wrap; no dialogue splits | Hollywood-standard pagination engine: `(MORE)` / `(CONT'D)`, `(CONTINUED)` / `CONTINUED:`, widow/orphan rules, **Dual Dialogue**, and **Locked A/B Pages**. |
| **Production Suite** | Missing in Bubliska | Complete shooting-script suite: **locked scene numbers**, **colored revision sets** (White → Blue → Pink → Yellow → Green → Goldenrod → Buff → Salmon → Cherry → Tan) with right-margin `*` change bars, **breakdown sheets**, and **production reports** (Scene, Character, Cast/DOOD, Location). |
| **Writing Ritual** | Always single-file (v5/Bubliska) vs. forced 40-page cap (DOS) | **Toggleable "DOS Ritual Mode"**: optional 30–40 page act segments (soft/hard cap), monochrome CRT theme, zero-chrome 80-col viewport, offline-only lock. |
| **Performance** | Full O(N) re-layout & full-doc clone undo | Incremental dirty-range pagination (`O(changed scenes)`) and command/patch-based undo stack with unlimited depth. |
