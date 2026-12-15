# Slugline engineering audit

Reviewed the Python engine, TUI, browser editor, local server, storage, import/export paths, PDF renderer and Mac host. The baseline combines `98c9179` on the CRT branch with the specifications from `7f414e6` on main. This is a source review and automated regression pass. The work is a preview pending interactive checks on an installed Mac.

## Findings addressed

| Priority | Finding and impact | Change and verification |
|---|---|---|
| High | The app builder recursively removed an existing output path before validating it. A mistaken destination could destroy unrelated work. | `build_macos_app.py` requires a new .app path, refuses occupied destinations and verifies icon dimensions on its PNG packing fallback. Tested an occupied destination and a fresh signed build. |
| High | The Mac export delegate removed the existing file before the replacement download finished. Cancellation could lose the original. | `macos_host.m` stages a sibling download and promotes it at completion. The native host compiled. Interrupted downloads still need a live test. |
| High | The original single global cursor and snapshot history cannot isolate simultaneous writers. Independent clients could apply changes to stale paragraph positions. | `room.py` separates client focus from document state, checks IDs and paragraph fingerprints under the server lock, and checks a document revision for structural changes. Two concurrent HTTP writes and a same-block conflict are covered. Use the room for multiple writers. |
| High | Debounced web edits could trail an immediate export or backup. Whole-text replacement also erased inline styles. | `web_ui.html` drains pending writes before exporting, taking snapshots or applying commands. `web_server.py` checks block identity and validates type first. Unchanged styled spans survive edits. Script checks cover the flush calls, with live rapid-key testing still outstanding. |
| High | The original local editor API assumed a trusted environment. Sharing its port would expose document-wide controls and recovery. | Restrict binding to loopback, validate local host and browser origin, require JSON for writes and restrict shared sessions to authenticated room operations, current-draft export and snapshot creation. Reject multi-file PPG in browser import. CLI project import remains available. Check origin, authentication and route boundaries in tests. |
| Medium | Native file-open while running sent a different field name from the web importer. | Accept the host's camel-case key alongside both existing spellings. Covered by the HTTP import test. |
| Medium | Pagination, TUI cursor tracking and scene lengths missed right-only lines. Long columns could be undercounted or the terminal cursor drawn in the wrong place. | Count each physical row once, include right-only overflow, and follow the correct lane during navigation. Covered by overflow and terminal tests. |
| Medium | One replaceable recovery slot is insufficient for draft history. Repeated recovery saves can displace an earlier script. | Immutable-by-convention MMX snapshots, temporary staging, digest checking, automatic changed-only saves and a safety snapshot before restoring. Tests cover tampering, invalid names, restore, undo and periodic saving. |
| Medium | Layout measurement alternated DOM writes and reads per text box. Status lookup walked all preceding rows on cursor movement. Scene estimates scanned the entire layout per scene. | Batch measurements, index status rows by block, and aggregate scene lengths in one traversal. New displays use native text. The benchmark below measures the engine only. |

## Outstanding risks

| Priority | Scope | Recommended follow-up |
|---|---|---|
| High | Solo editing in multiple tabs remains single-user. Import or opening a second file in a running Mac instance replaces the active document. Older desktop builds can discard new MMX fields on resave. | Use one solo tab. Export a version before switching files. Add a dirty-draft prompt, per-document recovery and explicit schema negotiation before distribution. |
| High | Room links are shared capabilities with no individual revocation. A server crash can lose acknowledged edits since the latest snapshot. Local browser drafts are volatile. | Use a trusted private tunnel. Revoke by stopping the room. For hosted use, add writer identity, access expiry and a durable edit journal before acknowledging writes. |
| Medium | A single textarea represents a long paragraph across pages. On-screen continuation links point to its editable origin. Hard locks are block-based. A single block spanning several pages cannot anchor each continuation independently. | Treat exported PDF as the pagination reference. Test long speeches, revision-only export and locked pages against actual production drafts. Add offset-aware page anchors. |
| Medium | Snapshot files are plaintext. They grow without automatic pruning. The process cannot verify that a sync client uploaded them. A digest is an integrity check only. | Use a dedicated private folder, monitor free space, and regularly restore copies on a second device. |
| Medium | The full editor still serializes the whole document for ordinary edits and keeps whole-document undo snapshots. Very large drafts may show latency or memory pressure. | Profile on real 120–180 page drafts. Prioritise incremental state responses, change-based history and viewport rendering if needed. |
| Medium | CLI legacy project loading expects locally trusted companion files. DOS encodings and line lengths can change text. The standalone PDF exporter writes directly to its requested path. | Convert to fresh files and compare text, scene numbers and page breaks before delivery. Use MMX as the working master. |
| Low | Packaging metadata, the engine and the Mac host report different historic versions. Building the app still relies on Python being available on the target Mac. | Choose one release version and test a clean machine before packaging for others. |

## Reproduce the checks

From the repository root run the standard tests, then the optional checks appropriate to the environment.

```sh
python3 -m unittest discover -s tests -v
python3 tests/connected_suite.py
node tests/check_displays.cjs
python3 tests/bench_parallel.py
python3 moviemaster.py convert examples/Night-Bus.mmx Night-Bus.pdf
python3 build_macos_app.py --output dist/Slugline.app
codesign --verify --deep --strict dist/Slugline.app
```

- The restricted test environment prohibited TCP listeners. The standard baseline ran 28 non-HTTP tests and produced 15 bind errors. The optional connected suite substitutes local socket pairs for connection setup and runs the same HTTP clients, request handlers and worker threads. All 43 baseline tests and 17 additional tests passed that way. Real TCP binding, tunnelling and connection lifetime remain untested.
- The JavaScript check compiled both inline scripts, checked control references and 13 selector choices, and exercised 500 combinations of geometry, device scale and zoom. This caught a non-integral device scale under manual zoom. The fix caps the zoom before snapping. A live browser preview was unavailable, so no frame rate, battery or interactive accessibility results are claimed.
- Python 3.15 on Apple silicon, 100 simulated scenes, 2,100 blocks after splitting, 84 pages. Best per-call mean of three batches was 8.4 ms for pagination, 32.8 ms for full state construction and JSON, and 0.0016 ms for an unchanged room poll and JSON in process. Measurements exclude transport, disk, painting and user input. An unchanged room response omits screenplay blocks.
- Rendered the sample PDF and checked the two columns, sync rows, character and dialogue alignment, closing direction and subsequent heading. Built a fresh ad-hoc-signed Mac bundle and verified its signature and bundled HTML. No notarisation, live application launch, real cloud upload or multi-computer session was tested.

## Interactive checks before release

1. Open Night Bus on macOS and in a desktop browser. Type into both sides. Immediately export and back up. Reopen each. Test paste, dictation, non-Latin text, undo and input-method composition.
2. Switch through all 13 views on a Retina laptop and an external display. Check escape routes, caret alignment and long scene headings. Resize the window and compare idle CPU, memory and keystroke latency after a minute.
3. Join from two devices. Type in opposite lanes, then the same paragraph. Verify conflict resolution, reconnect, download, orderly shutdown and recovery from the chosen folder.
4. Save over a disposable existing file, cancel mid-download and repeat after filling a test volume. Verify that the original survives and errors are visible.
