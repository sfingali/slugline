# Movie Master — Binary & Modern File Format Specification

**Purpose:** Define the byte-level binary specifications for legacy Movie Master `.SCR` formats (DOS v3.x, DOS v4.x, and Windows v5.x) based on reverse-engineering genuine sample files, specify exact **round-trip read/write rules**, and define the canonical native document format plus lossless/lossy mapping tables for **Fountain** and **Final Draft `.FDX`**.

---

## 1. Format Detection & Magic Signatures

Because the `.SCR` extension is overloaded (Movie Master DOS v3/v4, Movie Master Windows v5, Scriptware, AutoCAD Script, Windows Screensaver PE), the loader **MUST** inspect file content rather than relying on the extension:

| Format | Detection Rule | Priority |
| :--- | :--- | :---: |
| **DOS Movie Master v3.x `.SCR`** | Bytes `0..4` match ASCII `3.XX\n` (e.g. `33 2E 30 39 0A` for `3.09\n`, `33 2E 30 35 0A` for `3.05\n`) AND sentinel `0xFF` appears before byte 512 | 1 |
| **DOS Movie Master v4.x `.SCR`** | Bytes `0..4` match ASCII `4.XX\n` (e.g. `34 2E 30 34 0A` for `4.04\n`, `34 2E 30 30 0A` for `4.00\n`) AND sentinel `0xFF` appears before byte 512 | 1 |
| **Windows Movie Master v5.x `.SCR`** | Contains exact 26-byte TE Control sentinel `~`!@#$%^&*()-+|=-TeCfMt\r\n` (`7E 60 21 40 23 24 25 5E 26 2A 28 29 2D 2B 7C 3D 2D 54 65 43 66 4D 74 0D 0A`) AND starts with `11 0D 0A` | 2 |
| **Scriptware `.SCR` (Reject/Warn)** | Contains ASCII `"Scriptware Script"` at offset `0x1F` (not Movie Master; report clearly) | 3 |
| **`Bubliska` `.SEN`** | First line is `MOVIEMASTER 1`, `MOVIEMASTER 2`, `WRITER 1`, or `WRITER 2` | 4 |
| **Final Draft `.FDX`** | XML root `<FinalDraft DocumentType="Script" ...>` | 5 |
| **Canonical Native (`.mmx` / `.json`)** | JSON object with `"format": "moviemaster-next"` | 6 |
| **Fountain (`.fountain` / `.ftn`)** | Valid UTF-8 plain text fallback | 7 |

---

## 2. DOS Movie Master v3.x & v4.x `.SCR` Specification

Verified against `TEST3-1.SCR` (v3.09), `TEST3-2.SCR` (v3.09), `SEQ01.SCR`–`SEQ04.SCR` (v3.09), `COVER.SCR` (v3.05), `DRAC2.SCR` (v4.00), and `TEST.SCR` (v4.04).

### 2.1 Overall Binary Layout

```text
+---------------------------------------------------+
| Section 1: Fixed File Header (24 bytes v3 / 32 v4)|
+---------------------------------------------------+
| Section 2: Inline Role (Character) Table          |
|            Terminated by 0xFF                     |
+---------------------------------------------------+
| Section 3: Format Name & Element Margin Table     |
|            (12 × 3B in v3.x / 14 × 4B in v4.x)    |
+---------------------------------------------------+
| Section 4: Script Body Element Stream             |
+---------------------------------------------------+
| Section 5: EOF Trailer (0x0A 0x01 00 00 00 00 0A) |
+---------------------------------------------------+
```

### 2.2 Section 1 — File Header

#### Version 3.x (24 bytes: offsets `0x00`–`0x17`)
| Offset | Size | Example (`SEQ02.SCR`) | Meaning |
| :--- | :---: | :--- | :--- |
| `0x00` | 4 | `33 2E 30 39` (`"3.09"`) | ASCII software version (`"3.05"`, `"3.09"`) |
| `0x04` | 1 | `0A` | Version line-feed delimiter |
| `0x05` | 2 | `01 00` | Document flags (`u16 LE`: bit 0 = paginated/has sequence metadata) |
| `0x07` | 2 | `02 00` | Starting scene or segment index (`u16 LE`; `0x0000` unpaginated, `0x0002` in `SEQ02.SCR`, `0x002B` = 43 in `DRAC2.SCR`) |
| `0x09` | 7 | `32 00 00 00 00 00 00` | Null-padded ASCII starting **page number** string (e.g., `"1"`, `"2"`, `"6"`, `"12A"`) |
| `0x10` | 7 | `31 00 00 00 00 00 00` | Null-padded ASCII starting **scene/segment number** string (e.g., `"1"`, `"5"`) |
| `0x17` | 1 | `0A` | Header terminator (`0x0A`) |

#### Version 4.x (32 bytes: offsets `0x00`–`0x1F`)
Identical through `0x10`, with the second null-padded ASCII field extended from 7 bytes to **15 bytes** (`0x10`–`0x1E`), followed by `0x0A` at offset `0x1F`.

### 2.3 Section 2 — Inline Role (Character) Table
Immediately follows the header terminator (`0x18` in v3.x, `0x20` in v4.x). Contains 0 to 255 character role definitions used by Movie Master's `Roles` autocomplete and character breakdown reports:

```text
RoleEntry := (role_id: uint8) (name_ascii: bytes[!0x0A]+) (0x0A)
RoleTable := RoleEntry* (0xFF)
```

* Default empty script entry: `00 "NAME ?" 0A FF`.
* Multi-character example (`DRAC2.SCR`):
  `00 "BOB" 0A 01 "TED" 0A 02 "CAROL" 0A 03 "ALICE" 0A 04 "IGOR" 0A 05 "DENNIS" 0A 06 "MUFFIN" 0A FF`.
* `0xFF` unconditionally terminates the Role Table.

### 2.4 Section 3 — Format Name & Element Margin Table
Immediately follows `0xFF`:
1. **Format Name:** Zero or more ASCII bytes followed by `0x0A` (e.g., `"SCREEN\n"`, `"COVER\n"`, or empty `"\n"`).
2. **Element Margin Table:** Fixed-count array of element layout definitions. Column coordinates are 1-based character columns (standard 10-pitch Courier, 80-column DOS screen):

#### Version 3.x: 12 Entries × 3 Bytes = 36 Bytes `(left_col, right_col, line_spacing)`
| Index | Hex (Standard `SCREEN`) | Decimal `(L, R, Sp)` | Width | Mapped Screenplay Element |
| :---: | :--- | :--- | :---: | :--- |
| 0 | `2A 42 01` | `(42, 66, 1)` | 24 | **Character** (single column) |
| 1 | `19 3C 01` | `(25, 60, 1)` | 35 | **Dialogue** (single column) |
| 2 | `1E 37 01` | `(30, 55, 1)` | 25 | **Parenthetical** (single column) |
| 3 | `1C 2F 01` | `(28, 47, 1)` | 19 | **Dual Dialogue — Left Character** |
| 4 | `14 25 01` | `(20, 37, 1)` | 17 | **Dual Dialogue — Left Dialogue** |
| 5 | `18 24 01` | `(24, 36, 1)` | 12 | **Dual Dialogue — Left Parenthetical** |
| 6 | `39 4C 01` | `(57, 76, 1)` | 19 | **Dual Dialogue — Right Character** |
| 7 | `31 42 01` | `(49, 66, 1)` | 17 | **Dual Dialogue — Right Dialogue** |
| 8 | `35 41 01` | `(53, 65, 1)` | 12 | **Dual Dialogue — Right Parenthetical** |
| 9 | `0A 46 01` | `(10, 70, 1)` | 60 | **Slugline (Scene Heading)** |
| 10 | `0A 46 01` | `(10, 70, 1)` | 60 | **Action / Description** |
| 11 | `3D 4B 01` | `(61, 75, 1)` | 14 | **Transition** (right column) |

#### Version 4.x: 14 Entries × 4 Bytes = 56 Bytes `(left_col, right_col, line_spacing, style_flags)`
Contains the exact same 12 entries (each with a 4th `style_flags` byte, default `0x00`), plus 2 additional slots:
* Index 12: `0A 18 01 00` `(10, 24, 1, 0)` — **Shot / Left-Margin Cue**
* Index 13: `0A 46 01 00` `(10, 70, 1, 0)` — **General / Notes**

### 2.5 Section 4 & 5 — Body Element Stream & Control Codes
Immediately follows the margin table:
* **Element Header (3 bytes):** `(elem_type: uint8, elem_flags: uint8, sub_flags: uint8)`
  * Observed element/record codes:
    * `0x02 0x00 0x00` — Action / Body paragraph (`SEQ02.SCR`, `TEST3-1.SCR`, `TEST3-2.SCR`, `TEST.SCR`)
    * `0x02 0x01 0x01 <scene_num_ascii> 0x0A 0x03 0x00` — Numbered Scene Heading (e.g., `02 01 01 "5" 0A 03 00 "EXT TED DRA..."` in `DRAC2.SCR`)
    * `0x03 0x00` — Slugline / Scene Heading text lead-in
    * `0x03 0x01` / `0x03 0x02` — Character / Dialogue / Element transition markers
    * `0x06 0x00 0x00` — Cover / Centered block (`COVER.SCR`)
* **Inline Control Bytes:**
  * `0x11` — Soft/hard line return within an element (multiple consecutive `0x11` = blank vertical lines, e.g. title-page vertical spacing in `COVER.SCR` and `TEST3-1.SCR`).
  * `0x0A` — Record / paragraph terminator.
* **EOF Trailer:** `0A 01 00 00 00 00 0A` (or single `0x0A` in unpaginated minimal files).

### 2.6 Sidecar `.PPG` (Multi-File Script Project) Handling
Because DOS Movie Master splits a feature screenplay into 1–16 `.SCR` files listed in a `.PPG` manifest:
* **On Import:** If a `.PPG` file is opened (or sits alongside an opened `.SCR`), the importer **MUST** load all referenced `.SCR` segments in order into a single canonical document, preserving each segment boundary as an explicit `ActSegment` marker (allowing exact round-trip re-splitting!).
* **On Export to DOS `.SCR`:**
  * If the document fits within a single DOS segment (≤ 60 KB / ~40 pages), write one `.SCR`.
  * If larger (or when exporting from **DOS Ritual Mode** with act segments), automatically split at segment/scene boundaries into `NAME01.SCR`..`NAME16.SCR` (strict 8.3 uppercase filenames), populate the header's starting page/scene fields sequentially, and emit a matching `NAME.PPG` manifest.

---

## 3. Windows Movie Master v5.x `.SCR` Specification

Verified against `Drac1-v5.scr` (9,702 B), `MM5-s01.scr` (3,637 B), and `MM5-lorem.scr` (33,127 B).

### 3.1 Two-Part Binary Structure

```text
+------------------------------------------------------------+
| Part 1: Plain Text Stream (Windows-1252 / CP1252)          |
|         - Header/Footer block framed by 0x11 / 0x10        |
|         - Paragraphs terminated by 0x15 0x0D 0x0A          |
|         - Soft wraps as 0x0D 0x0A                          |
|         - Hard page breaks as 0x0C                         |
+------------------------------------------------------------+
| Sentinel (26 bytes): ~`!@#$%^&*()-+|=-TeCfMt\r\n           |
+------------------------------------------------------------+
| Part 2: Sub Systems TE Edit Control Binary Metadata        |
|         - Style definitions ("Normal", "Default Paragraph  |
|           Font", "Courier" font descriptors)               |
|         - Paragraph-to-element style run table             |
|         - Character Role table (e.g., CAROL, ALICE, IGOR)  |
|         - Margin & page metrics (IEEE-754 little-endian    |
|           doubles in inches, e.g. 0x3FD3333333333333)      |
|         - Continuation strings ("CONT'D", "MORE")          |
+------------------------------------------------------------+
```

### 3.2 Control Bytes in Part 1
* `0x11 0x0D 0x0A` — Opens/closes the running header/footer template block (bytes `0x00`–`0x27` typically hold page number token `"2.    "` and spacing lines).
* `0x10 0x0D 0x0A` — Separates header, footer, and body regions.
* `0x15 0x0D 0x0A` — Hard paragraph break (end of screenplay element).
* `0x0D 0x0A` (without preceding `0x15`) — Soft line wrap within a paragraph (re-joined with a single space on import).
* `0x0C` — Explicit hard page break.

---

## 4. Round-Trip `.SCR` Strategy (Lossless Preservation)

To guarantee **full round-trip read & write** of legacy `.SCR` files (v3.x, v4.x, v5.x) without corrupting unknown undocumented control bytes:

1. **Dual-Layer Preservation:** When importing any `.SCR` file, the canonical native document stores:
   * Parsed semantic screenplay blocks (`Element` AST) + extracted Roles + extracted Margin Table + segment boundaries.
   * An optional `legacyBlob` metadata attachment preserving the original `.SCR` version (`3.09`, `4.04`, `5.0`), untouched printer/TE metadata blocks, and any unrecognized control codes anchored to block IDs.
2. **Encoding Transcoding:**
   * Canonical text is always **UTF-8**.
   * On `.SCR` export: convert smart punctuation (`‘’` → `'`, `“”` → `"`, `—` → `--`, `…` → `...`), map Latin diacritics to CP437 (DOS v3/v4) or CP1252 (Windows v5), and emit a non-blocking preflight warning listing any unmappable glyphs before writing.
3. **Byte-Exact vs. Semantic Round-Trip:**
   * Unedited blocks + preserved metadata round-trip cleanly into valid v3.09, v4.04, or v5.0 `.SCR` files that open natively in original DOSBox Movie Master v3.09/v4.04 and Windows Movie Master v5.0.
   * Features that do not exist in DOS v3/v4 (e.g., colored revision backgrounds, breakdown tags, Unicode CJK) are preserved in the canonical file and gracefully degraded with a clear export report when targeting `.SCR`.

---

## 5. Canonical Native Format (`.mmx`) & Modern Interop

### 5.1 Canonical Native Format (`.mmx` — UTF-8 JSON)
Human-readable, diff-friendly, versioned JSON stored atomically via the `.TMP` → `.OLD` → `.BAK` transaction pattern inherited from `Bubliska/movie-master`:

```json
{
  "format": "moviemaster-next",
  "schemaVersion": 1,
  "meta": {
    "title": "DUNE",
    "credit": "Screenplay by",
    "authors": ["Eric Roth"],
    "source": "Based on the novel by Frank Herbert",
    "draftDate": "2026-12-08",
    "contact": "",
    "formatPreset": "film-production",
    "ritualMode": { "enabled": false, "segmentPageCap": 40, "enforceCap": "soft" }
  },
  "sceneLock": {
    "numberingVisible": true,
    "locked": true,
    "registry": [{ "id": 1, "base": 1, "suffix": 0, "deleted": false }]
  },
  "pageLock": {
    "locked": false,
    "lockedPages": []
  },
  "revisions": {
    "activeSetId": "rev-blue",
    "sets": [
      { "id": "rev-white", "name": "Full White", "color": "#FFFFFF", "mark": "", "date": "2026-11-01" },
      { "id": "rev-blue",  "name": "Blue",       "color": "#CCE5FF", "mark": "*", "date": "2026-12-08" }
    ]
  },
  "roles": ["PAUL", "CHANI", "STILGAR"],
  "segments": [{ "id": "seg-1", "title": "ACT I", "startBlockId": "b-0001" }],
  "blocks": [
    {
      "id": "b-0001",
      "type": "scene",
      "sceneId": 1,
      "revisionId": "rev-white",
      "dualGroup": null,
      "runs": [{ "text": "EXT. ARRAKIS DESERT - DAY", "bold": false, "italic": false, "underline": false }],
      "breakdown": { "cast": ["PAUL"], "props": ["STILLSUIT"], "sfx": [], "notes": "" }
    }
  ],
  "legacySCR": null
}
```

### 5.2 Cross-Format Fidelity Matrix

| Feature | Native `.mmx` | Final Draft `.FDX` | Fountain `.fountain` | DOS `.SCR` (v3/v4) | Win `.SCR` (v5) | PDF Export |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Core 6 Elements + Shot/General** | Full | Full | Full | Full | Full | Full |
| **UTF-8 / Full Unicode** | Full | Full | Full | Transcoded (CP437) | Transcoded (CP1252) | Full (embedded font) |
| **Inline Bold / Italic / Underline** | Full | Full | Full (`*`/`**`/`_`) | Printer codes / stripped | Full (TE styles) | Full (4 font faces) |
| **Dual Dialogue** | Full | Full (`<DualDialogue>`) | Full (`^` suffix) | Full (L/R columns) | Full | Full |
| **Locked Scene Numbers (`11A`/`0A`)** | Full | Full (`Number="..."`) | Full (`#11A#`) | Full (header/tag) | Full | Full |
| **Locked A/B Pages** | Full | Full | Lossy (comment) | Full | Full | Full |
| **Colored Revisions & `*` Bars** | Full | Full (`<Revisions>`) | Lossy (notes) | Partial (`*` marks) | Full | Full (optional tint) |
| **Breakdown Tags & Reports** | Full | Full (`<TagData>`) | Lossy (notes) | Partial (Roles/Scenes) | Full | Exportable PDF reports |
| **Act Segments / Ritual Mode** | Full | Lossy (bookmark) | Full (`# Act I` section) | Full (`.PPG` multi-file) | Single file | Page-break optional |
