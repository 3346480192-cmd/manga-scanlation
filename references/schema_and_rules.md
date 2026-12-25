# Schema, CLI contracts, and rules

## Evidence and limitations

Check engine observations against the guarded run and the images being delivered.

## Configuration and runtime authorization

Use the project interpreter with `-X utf8 -I <skill>/scripts/run_local_guarded.py`. Loading engine code is authorized. Keep task settings/review data outside the repository. Direct inspection of tracked sources/configuration, access to `.env` or `config/config.json` and edits to tracked files are prohibited.
The launcher blocks protected opens, neutralizes dotenv and audits to `config.parent.parent/evidence/guard.jsonl`. Local-only backends are required. Direct external sockets are blocked; local proxies may carry traffic. Public weights may be downloaded solely for local inference. External translation, OCR, rendering and colorization APIs are prohibited.
`prepare-configs` constructs all three configs from `safe_config()`, independent of repository settings and bundled presets. Its `--repo-root` argument is unused.

| Setting | Runtime setting |
| --- | --- |
| Translator | `translator.translator="none"`, `target_lang="CHS"` |
| Detector/OCR | `detector.detector="default"`, `ocr.ocr="48px"` |
| Inpainting | `inpainter.inpainter="lama_large"`, `inpainting_precision="fp32"` |
| Colorizer/upscale | `colorizer.colorizer="none"`; `upscale.upscaler="mangajanai"`; `upscale_ratio=null` for extract/render, `2` for upscale-only |
| Render | `renderer="default"`, `optimize_line_breaks=false`, `disable_system_fonts=true` |
| CLI | `use_gpu=true` unless CPU selected at setup or by override, `format="png"`, `batch_concurrent=false` |

For every output, the helper first sets these `cli` flags false: `template`, `save_text`, `load_text`, `export_from_local_json`, `upscale_only`, `colorize_only`, `inpaint_only`, `translate_only`, `render_only`, `export_editable_psd`, `psd_script_only`. It then applies:

| Output | Enabled/changed fields |
| --- | --- |
| `extract_raw.json` | `cli.template=true`, `cli.save_text=true`, `upscale.upscale_ratio=null` |
| `render_from_json.json` | `cli.load_text=true`, `cli.save_text=true`, `cli.overwrite=true`, `upscale.upscale_ratio=null`; PSD options when requested |
| `upscale_only.json` | `cli.upscale_only=true`, `upscale.upscale_ratio=2` |

`--no-gpu`, `--format`, `--system-fonts`, and `--auto-optimize-breaks` affect all three. `--font` only sets the configuration field `render.font_path`. To select a font for an individual region, set its `font_family` to the full path of a local font file. `--psd-script-only` enables both editable export and script-only mode. No CLI scale or general JSON-override flag is implemented.
Python-only `safe_config(overrides)` accepts detector `default|ctd`, OCR `48px|mocr`, inpainter `lama_large|lama_mpe`, renderer `default`, colorizer `none` and upscaler `realcugan|mangajanai`. Other values leave the allowlisted defaults in place.
Default MangaJaNai auto-selects 2x grayscale/color weights; if overriding to Real-CUGAN for native 2x, pin a 2x weight in the task config. Always verify decoded PNG dimensions before extraction. [Input preparation](../SKILL.md#phase-0--preflight-image-inspection-optional-preprocessing)

## Helper CLI

```text
preflight [--repo-root <engine>] [--check-ps] [--require-ready]
fonts [--text <sample>]
prepare-configs --work-dir <dir> [--repo-root <engine>] [--psd | --psd-script-only]
  [--font <name-or-path>] [--system-fonts] [--format png|jpg|webp] [--no-gpu] [--auto-optimize-breaks]
pack-review --input <image-or-dir>... --out <review.json> [--series-glossary <glossary.json>]
  [--only-pages <stem>...] [--only-missing-output <delivery>] [--require-psd]
mask-preview (--input <image-or-dir>... | --review <review.json>) --out <file-or-dir> [--only-pages <stem>...] [--bbox X0 Y0 X1 Y1] [--grid <step>]
mask-preview --input <image-or-dir>... --risk --out <new-directory> [--only-pages <stem>...]
inpaint-preview --input <image-or-dir>... --out <new-directory> [--rendered <PNG-or-dir>...] [--only-pages <stem>...] [--all] [--edits <edited-pack> <apply-receipt> <post-report>]...
ocr-baseline --input <image-or-dir>... --out <ocr.json> [--only-pages <stem>...]
apply-review --review <review.json> [--record-edits] [--ocr-baseline <ocr.json> [--applied <receipt>...]]
  [--series-glossary <glossary.json>] [--only-pages <stem>...] [--keep-font-size | --fit-dialogue]
  [--keep-rich-text] [--raw-breaks] [--no-backup]
qc-check --input <image-or-dir>... [--only-pages <stem>...] [--strict]
  [--baseline <ocr.json> [--applied <receipt>... | --pre-render <pre.json>]]
record-page --output <delivery> --image <source> --stage extracted|reviewed|rendered|accepted|needs_review|preserved
  [--png <file>] [--psd <file>] [--rounds 0|1|2] [--note <text>] [--require-psd]
resume-status --input <image-or-dir>... --output <delivery> [--require-psd]
```

- `preflight` checks interpreter existence, isolated dependency imports, CUDA, weight filenames and write permissions. With `--require-ready` a failed inventory returns 1. It always reports `models_verified_loadable=false`. Optional Photoshop discovery returns candidates and `photoshop_execution_verified=false`. See [Windows migration](windows-migration.md) for the separate inference check.
- `pack-review` recursively discovers supported images, naturally sorts full paths, excludes `manga_translator_work`, and filters by stem. With `--only-missing-output`, it skips pages the delivery receipts and file hashes identify as complete. Set `--require-psd` when PSD is also requested. Keep output outside input trees and disambiguate duplicate stems, since stem filters select every match.
- `qc-check` emits `{"pages":[{"page":...,"errors":[],"warnings":[]}]}`. Ordinary errors return code **1**; with `--strict`, warnings also return **1**. No input images also returns **1**. Caught operation failures (`ValueError`, `OSError`, `KeyError`, `TypeError`) produce an `error` JSON object on stderr and code **2**; argument-parser errors also use code 2. Other uncaught exceptions may produce a traceback, so do not infer every failure has structured JSON. Successful helper commands return 0; a preflight report may contain failed checks even with exit 0.

### Chapter QC and repairs

Use the finalized, named working images for extraction and all later coordinates. Run `ocr-baseline --input <working-dir> --only-pages <translated stems> --out <ocr.json>` immediately after extraction. It binds each unique case-insensitive stem to the SHA-256 of both image and OCR project. Publication is read-only and refuses overwrite. Keep preview JPEGs and the editable pack separate.

1. Save the edited pack and the successful JSON output of `apply-review --review <edited> --record-edits` (optionally `--only-pages`) in each round. This receipt identifies the edited pack by hash and records only applied pages, their before/after project hashes, attempt and structural replacements. Inspect `mask_refinement_warnings` and `ellipsis_cleanup`, then repack. A partial failure requires recovery from the matched checkpoint.
2. Run `qc-check --input <working-dir> --only-pages <expected stems> --baseline <ocr.json> --applied <apply-result.json>` and save stdout as `pre.json`. For repairs pass the chosen previous post-QC report first, followed by the new apply receipt(s) in order. Every selected stem must have an image, project and matching baseline. A subset of the chapter is valid.
3. Use a fresh output directory. Verify successful render summaries, writeback of each named project and one decoded PNG matching its working image dimensions. Immediately scan the same inputs with `--baseline <ocr.json> --pre-render <pre.json>` and save a separate post report. Post-QC accepts engine-inserted `[BR]` with known vertical punctuation serialization and warns to inspect the column breaks, while rejecting changed text and moved or deleted existing breaks. Compare the previous accepted, pre- and post-render sizes by box. QC compares unique exact OCR boxes; duplicate, unmatched, split/add replacement and merged boxes need visual review. Without verified edit history, same-box shrinkage is provisional. The 85% threshold is exclusive; `--strict` promotes warnings. Directory values come from the saved project. Single-page geometry supplies runtime sizes. Read every page and compare each selected crop at 1:1 with `inpaint-preview --rendered`; include the adopted mask edits with `--edits`. Follow the [visual delivery checks](scanlation-work-guide.md#交付检查) for ordinary white balloons, missed regions and single-page `--all`.
4. Stage identical source bytes, current project, matching `inpainted/<stem>_inpainted.*`, `ellipsis/<image-name>/` when present and the apply marker `qc/<stem>.json` from `manga_translator_work`. Repack at the staged path. Keep the originals mapping inactive. Verify cache reuse in the log; changed masks require a fresh background. Before registering acceptance, copy back the chosen project, cache, ellipsis records and marker together, verify their hashes against that checkpoint and bind the final PNG to the canonical image using `record-page`. Verify preserved originals byte for byte and reconcile the final inventory with `resume-status`, the reader and ZIP.

On repairs pass `--ocr-baseline <ocr.json> --applied <chosen-post.json>` to `apply-review`, appending any later apply receipts in order. Original OCR project bytes start a fresh history. Otherwise the source image, baseline, project hash and attempt marker must match the adopted chain, or a cumulative marker must match the current project exactly. Recover older markers with the matching receipts. Unverified history stops the apply before project writes. Keep using `--record-edits` for the next round.

Unlocked pages restore positive finite OCR sizes for unique exact boxes whose size was unchanged in the edit. Split children, additions and merged targets stay excluded across the adopted history. A page lock skips all resets, including a locked dictionary page with only mask edits. `--fit-dialogue` unlocks dictionary pages and preserves this edit's explicit sizes. Legacy lists with any prior or explicit lock skip resets and retain existing locks on mask-only repairs. Nonempty `ocr_font_size_resets` lists the page, input region ID, old and restored sizes.

Alignment, ellipsis-line, size and refit hints are advisory. Unresolved column groups block apply, QC and acceptance. A missing field is not proof of coverage. Use the current project and region IDs for each report.
- Mask risk can include `column_hints` (region_id, right_columns, total_columns) for staggered upright text. Review every flagged group before alignment. Even an unlisted or two-column balloon needs visual review.
- Rendered inpaint preview with a mask can include `size_hints` (region_ids, sizes) for nearby upright same-font Chinese on clear paper. Check emphasis, whitespace and borders on the full page.
- Review dry runs (`mask-preview --review`) and static, pre- and post-QC can include `alignment_hints` (region_id, alignment, columns). Check explicit `v` text with at least two nonblank `[BR]` columns, a letter or digit, and alignment other than `left` (including absent). Dry-run IDs refer to the proposed output after structural edits. Check post-render IDs again for automatic folds. Record justified exceptions per balloon.
- The same dry run and QC stages can include `ellipsis_line_hints` for explicit `h` text with multiple nonblank `[BR]` lines. Each item has a zero-based output `region_id`, zero-based `line_ids` containing only ellipses (… or runs of at least three ASCII/fullwidth dots, ignoring spaces), and `line_count`. These are review locations, including after automatic breaks. Inspect the rendered gaps even for previously adjusted lines. Per-region `line_spacing` affects all gaps in that region. Do not change the chapter default, expand dots or insert blank lines.
- Verified post-QC can include `refit_hints` (region_id, before, after) for a same-round size decrease without a direct comparison, using a unique unchanged box and translation. For a verified vertical spelling below, also allow an unchanged, unique box with exactly the predicted visible text and no new breaks. Never use this hint to restore sizes or as a prior approval.

Verified pre-QC with an apply ID can record `vertical_ellipsis_expected` in a `font_sizes` row for plain `v` text containing an isolated `…`. This only predicts the engine spelling. It does not rewrite text or masks. The additional post-QC match requires plain vertical output, the original `translation_raw` with at most valid added breaks, and the exact visible rendering of that raw text (`…` or `……` → `︙`, `——` → `││`). Mixed adjacent ellipses or runs over two are excluded. Added breaks must agree in both fields, preserve existing boundaries and glyph counts, and still warn. Old reports get no new allowance. Check standalone six dots as `︙︙` on the image.

### Column decisions

The helper recomputes `column_hints` on current input and checks the proposed structure. Dry-run `pending_columns` uses input IDs. New hits in `pending_output_columns` use proposed output IDs. A flagged `split` needs distinct boxes with explicit nonblank translations and centers inside the source group. First and last children must intersect their respective column groups horizontally, start on opposite sides in right-to-left order and clear each other's centers. Inspect contours and wording manually. Ordinary groups without a hint retain existing rules.

For a verified single group or intentional removal/merge, put a nonblank `column_reason` on the input region and use `--record-edits`. For new output hits check the corresponding child, addition or merge target. The reason does not waive malformed splits. Missing decisions stop the selected batch before any project, backup, marker or cache is changed. Check each applied page’s `column_reviews` including input and resulting IDs. Entries with `scope=output` refer to new output hits. Repack after edits.

Use `--record-edits` for all flagged groups and their repairs. QC and `record-page --stage accepted` recheck current geometry. The marker carries the split bounds and child IDs into later rounds (`scope=carried`). To undo a split, restart from its verified parent. A retained exception requires the matching source, attempt, decision digest, output ID, lines, wording, direction, angle, rich payload and translation. Legal added folds still warn in post-QC. Restate any single-group reason on the next edit, even after changing direction. Keep the matching QC marker with the project. Resume rechecks the accepted receipt’s `column_binding` and routes unresolved legacy groups to `visual_review`. Use `needs_review` for unresolved artwork.

### Engine invocation

Guarded local engine commands share a process lock at `<system temp>/manga-scanlation-gpu.lock`. Set `SCANLATION_GPU_LOCK` to override its path outside the engine repository. After acquisition the launcher records `gpu_lock_wait_seconds` in `guard.jsonl`, then times the engine run. Help (`-h` or `--help`), `--describe-config`, `--describe-export` and the outer `--export-existing` skip the lock. A geometry render spawned by export acquires it.

Use the full launcher path. PowerShell example (use UTF-8 output when saving helper JSON):

```powershell
$env:PYTHONUTF8 = '1'
$skill = Join-Path $HOME '.codex\skills\manga-scanlation'
. (Join-Path $skill 'scripts\runtime.ps1')
$scanlationLauncher = Join-Path $skill 'scripts\run_local_guarded.py'
& $scanlationPython -X utf8 -I $scanlationLauncher local -i '<low-res>' -o '<out>' --config '<configs>\upscale_only.json' -v
& $scanlationPython -X utf8 -I $scanlationLauncher local -i '<working-input>' --config '<configs>\extract_raw.json' -v
# Apply, repack and run pre-render QC before rendering.
& $scanlationPython -X utf8 -I $scanlationLauncher local -i '<working-input>' -o '<output>' --config '<configs>\render_from_json.json' -v
```

Check summaries, writes and decoded images even with engine exit code 0. Select the workflow in `cli.*`. There are no top-level `--workflow` or `--resume` flags. For the engine subprocess route (`--subprocess --memory-limit <MB> --batch-per-restart <N>`), set format, batch size and attempts in the config. This route needs separate runtime verification.

### Explicit PSD export after single-image rendering

```powershell
& $scanlationPython -X utf8 -I $scanlationLauncher local -i '<image>' -o '<output>' --config '<configs>\render_from_json.json' -v
& $scanlationPython -X utf8 -I $scanlationLauncher --export-existing '<image>' --config '<configs>\render_from_json.json'
```

Use `evidence/<stem>-render-geometry.json` from the exact single-image render above. The `load_text` workflow alone does not produce a PSD with `export_editable_psd=true`. Geometry binds the SHA-256 of image, complete project and config. Ordered regions must match lines and translation with four finite destination points. Stale or absent geometry triggers a fresh guarded single-image render. Reopen the PSD and verify editable text layers, ⁉, numeral orientation and font fallback; retain the visually verified engine PNG and report PSD appearance separately.

## Actual review schema

```json
{"schema":"scanlation.review.v1","glossary":{},"pages":[
  {"page":"001","image":"<absolute image path>","project":"<absolute project JSON path>",
   "source_sha256":"<SHA-256 of project file bytes>","regions":[
     {"region_id":0,"bbox":[10,20,100,160],"text":"原文","translation":"译文"}]}
]}
```

Project location is `<image-parent>/manga_translator_work/json/<stem>_translations.json`. Supported project containers are the observed absolute-image-path-keyed envelope, a direct page dictionary with a `regions` list, and a legacy region list. The helper uses `page_body` to unwrap the page for operations while preserving the original outer keys on writeback. Hash the complete project JSON, preserving outer keys, dimensions and unknown metadata. Set flags and masks on the inner page dictionary. Apply checks that the project path matches the image-derived path and that its current hash equals `source_sha256`. It does not independently validate the envelope's `schema` value. Preserve emitted metadata; do not handcraft hashes to bypass stale-pack rejection.

### Observed engine project envelope

```json
{"<absolute_image_path>":{"regions":[],"mask_raw":"<base64 PNG>",
                          "original_width":1284,"original_height":1826}}
```

Region IDs are zero-based indices into the selected page body at pack time. Apply rejects duplicate/out-of-range IDs. They can change after merge, split, add, or removal. After **every apply**, repack before editing again, including text-only repairs. If a multi-page write partially fails, inspect/repack the affected projects before recovery; writes are not a multi-file transaction.

Copied fields, when present: `center`, `angle`, `direction`, `alignment`, `font_size`, `font_family`, `fg_colors`, `bg_colors`, `line_spacing`, `letter_spacing`, `stroke_width`, `source_lang`, `target_lang`, `translation`, `translation_rich`. The pack adds `bbox` from project `lines` and `text` from `text` or joined `texts`. Base64 masks/overlays and original `lines` are not included.

For existing regions, editing `text` corrects the OCR transcription. Editing `bbox` alone leaves geometry unchanged. `center` is writable. Structural additions/splits accept explicit `lines` or `bbox`, and optional `texts`/`text`. Page-level `add_regions` is added manually; region operations use `action`, `merge_into`, or `split`.

Glossary loading preserves the supplied JSON value; use an object because apply merges with dictionary `update`. New values overwrite matching keys, so reconcile terms explicitly before apply. This is not an automatic conflict resolver.

## Apply behavior, geometry, and masks

Engine regions require a nonempty list of nonempty strings in `texts` (`[" "]` is valid for annotations), plus nonempty finite numeric `lines` of shape `(N,4,2)`. New regions require `lines` or positive-extent `[x0,y0,x1,y1]` bbox; the helper constructs the quadrilateral and center. It does not check image bounds or all geometric conflicts. Keep coordinates in the current input image's space.

### Prevent originals mapping from overwriting translations

`load_text` may import `originals/<stem>_original.json` over reviewed text. Apply renames the mapping to a `.source.bak` backup. Leave it inactive and recheck after re-extraction. Keep project backups and use fresh pack hashes independently.

Ordinary edits preserve unknown metadata, lines, masks, overlays, export paths, and preprocessing markers by modifying the loaded document. Changes synchronize `translation_raw`; unless `--raw-breaks`, supported newline forms normalize to `[BR]`. `--raw-breaks` does not make invalid breaks acceptable to QC.

Changed plain text removes stale `translation_rich` by default. An unchanged old rich payload in the pack is not reapplied over changed plain text; an explicitly changed subset-valid payload may be applied. `--keep-rich-text` can retain old content, so only use it when text consistency and engine compatibility are established; it is not a validation bypass.

For dictionary page bodies (direct or image-keyed), translation/merge/split/add changes set `skip_text_replacements=false` and `skip_font_scaling` to whether size was locked. An explicit changed existing-region `font_size` or `--keep-font-size` locks the whole page. Explicit child/add sizes also lock the page. To fit lengthened dialogue first, apply with `--fit-dialogue`, render, then use the realized dialogue sizes in the geometry record when locking smaller annotations. Unrelated style-only edits do not automatically reset those flags. Legacy list projects receive per-region replacement/scaling flags in the mask-edit branch only; do not assume identical flag semantics for ordinary legacy edits.

| Operation | Actual behavior |
| --- | --- |
| `action:"keep_original"` (also truthy `keep_original`) | Remove region; clear its original `lines` polygons from mask; invalidate background cache |
| `merge_into:<index>` | Append source lines/texts to target; join target translation then source translation with `[BR]`; clear target rich text; recompute target center; remove source |
| `split:[...]` | Replace region with children built from original style and supplied geometry/text; remove inherited rich text; leave mask unchanged |
| Page `add_regions:[...]`, `erase_background:false` | Append valid new region; leave mask unchanged |
| Page `add_regions:[...]`, `erase_background:true` | Append region; paint its polygons white in mask; invalidate cache |

Merge targets cannot be removed/split or themselves be merging. Avoid combining incompatible operations on one region; `keep_original` is handled before split. Split does not expand or clear mask coverage: keep it within existing erased areas or resolve coverage explicitly through supported mask operations. The helper does not infer mask changes from changed placement.

Mask editing decodes `mask_raw` PNG to grayscale, preserving a data-URL prefix if present, and draws polygons in operation order. Overlapping keep/erase regions are not reconciled automatically. Inspect overlaps to protect artwork. Dictionary page bodies need their inner `mask_raw` for mask-changing operations; an image-keyed envelope does not move that mask to the outer root. Legacy mask edits require one unambiguous shared mask and at least one output region to retain metadata; otherwise they fail. Mere region deletion/blank translation does not protect ink already present in the mask.

Apply prepares selected pages before writes, blocks structural errors, but deliberately excludes `empty translation` and `invalid break` from that pre-write gate. QC remains mandatory. Backups use `.bak`, then a hash-suffixed `.bak` when necessary without replacing an existing backup. Cache invalidation removes only matching `<stem>_inpainted` images in the task's inpainted folder, before JSON replacement. Atomic writes use a same-directory temporary file, flush/fsync, and `os.replace`; cache deletion, multiple pages, and glossary writes are not one transaction. Even no-op selected pages are included in writes, so always repack.

## Plain text and conservative rich-text subset

### Separate vertical ellipsis

Set the boolean `clean_trailing_ellipsis` on an existing vertical dialogue region after visually confirming a separate six-dot source column and keeping the pause in its translation. The helper checks dot size, count, spacing, surrounding white paper, the corridor to the last source column and neighboring text bounds. It clears one narrow strip only after checking for other ink throughout that strip. The six dot boxes and actual strip are recorded under `ellipsis_cleanup` in the `apply-review` result. `review` calls for a visual check. An already covered column keeps its existing clean background. The task-local project retains the previous mask in the changed strip for a later `keep_original`. Keep punctuation-only balloons and lettering over artwork under the normal visual workflow.

Intentional line breaks use `[BR]`. QC rejects actual CR/LF, escaped newline forms, HTML breaks, `【BR】`, initial/final breaks and consecutive breaks separated only by whitespace. Check meaning after normalization. Generated configs default to line-break optimization off. Visually check `v/h`, outside-bubble fit (including strict fallback), punctuation orientation, `tcy` and rotation.

### Canonical richtext.v1 observed at runtime

```json
{"format":"richtext.v1","blocks":[{"type":"paragraph","inlines":[
  {"type":"text","text":"你","style":{}},
  {"type":"tcy","content":[{"type":"text","text":"!?","style":{}}]}
]}]}
```

Only canonical paragraphs with text/tcy inline nodes pass the public validator; `tcy.content` holds inline nodes. `schema/paragraphs/runs`, unknown structures and unverified Ruby are outside this subset. Text style accepts `fontFamily/fontSize/color/bold/italic/tcy/transform/stroke/outerStroke`. Transform accepts finite numeric `offsetX/offsetY/rotation`; stroke objects allow `color/width/enabled` and require finite nonnegative widths when supplied. Prefer plain translation and check rich rendering in the engine and any requested PSD.

## QC and delivery evidence

`qc-check` errors include missing projects, invalid project/region structure, empty/nonstring `texts`, malformed lines, nonstring translation, nonempty source with empty translation, invalid breaks, and rich text rejected by the subset validator. Keep-original regions have been removed by apply, so QC has no generic exemption for an unexecuted keep flag.

Warnings: Japanese kana, mismatched bracket/quote counts, regions without `mask_raw`, commas and enumeration commas (`，`, `︐`, `、`, `︑`), and periods (`。`, `︒`) before `[BR]` or at the end of a region’s translation. Bracket checks compare counts, not nesting/order. Warnings become code 1 under `--strict`; otherwise review them explicitly. A maskless blank-background annotation may be intentional. No-input code 1 must not be mistaken for an empty successful chapter.

| Artifact | Review purpose |
| --- | --- |
| `config.parent.parent/evidence/guard.jsonl` | Guard audit events; not a complete network-traffic audit |
| Engine console and `result/log_*.txt` | Per-page success/failure, including failures hidden by exit 0 |
| `result/<run>/bboxes.png` | Detection misses/false positives |
| `rearrange_*.png` | Spread/long-strip segmentation |
| `result/<run>/inpainted.png` | Residual ink, blur, damaged artwork before lettering |
| `balloon_fill_boxes.png` | Bubble fit and placement |
| `manga_translator_work/inpainted/<stem>_inpainted.*` | Background cache; reusable only when source/mask remains valid |
| `evidence/<stem>-render-geometry.json` | Single-image render geometry required by explicit PSD export |
| `manga_translator_work/psd/` | Reopen actual PSD and verify editable text and appearance |

## Lettering and page receipts

Use two or three ordinary bubbles as chapter references; inspect long/short dialogue, spacing, breaks, and the actual glyphs at reading size. In mixed layouts, apply `--fit-dialogue`, inspect the single-image geometry and transfer realized dialogue sizes to a fresh pack before adjusting notes and applying `--keep-font-size`. Check both renders and clean art.

Record the completed stage in `<delivery>/.scanlation`. Receipts are written atomically under a key derived from the case-folded absolute source path. Inspect each decoded output before acceptance. The helper checks file hashes. A preserved receipt requires equal source/copy hashes. Keep original names and extensions when copying. Supply `--psd` only after reopening the export. `--rounds` accepts 0–2. Receipts contain source path and SHA-256, project hash, stage, rounds, note, PNG and PSD paths/hashes, and the PSD requirement.
`resume-status` emits `[{"image":"<path>","next":"<step>"}]`. Follow `verify_existing / extract / translate / qc_and_render / copy_original / visual_review / repair / report_issue / export_psd / complete`. Legacy output needs verification. Use the same delivery directory and PSD requirement with `pack-review --only-missing-output`. Recheck pages after manual changes to outputs, configs or fonts.
`page.erase_polygons` accepts four-point quadrilaterals in working-image pixels, updates the removal mask and invalidates the cached clean background without adding a text layer. Check the fresh clean image.

### Replacing a mask around letters over artwork

```json
{"mask_refinements":[{"bbox":[170,760,225,820],
  "polygons":[[[177,766],[218,769],[215,798],[178,813]]]}]}
```

Use integer pixel coordinates of the current working image. `bbox` is `[left, top, right, bottom]`, with right and bottom excluded. Each polygon needs at least three vertices and positive area. Rectangles must stay inside the image and must not overlap each other. A nonempty erase patch cannot touch a `keep_original` region. If the rectangle meets multiple source regions, list their intended indices in `region_ids`. An omitted intersecting region blocks the edit. A connected old mask crossing the rectangle boundary warns to inspect and enlarge the box. Refinements run after other mask operations. They preserve the mask outside their rectangles and invalidate the affected page's cached clean background. Compare the fresh clean background with the source at full size before accepting the render.

Use `mask-preview --input` for the stored `mask_raw`, or `--review` for a read-only dry run of apply's path, complete project hash, region and mask checks in their usual order. Each preview needs a unique shared mask in the working image's dimensions. Select distinct existing stems with `--only-pages`. Put output outside all input trees. One page accepts a PNG path or directory. Multiple pages require a directory and write `<stem>-mask-preview.png`. A half-open `--bbox` crops one page. Grid ticks use absolute working-image pixels (default 50, `--grid 0` hides them).

Red overlays the final erase mask on the source. Cyan outlines each replacement rectangle. Bright green marks the surviving old mask 8-connected to the old ink inside that rectangle, excluding all patches. The page's `mask_refinement_warnings` match apply verbatim. Each entry in `leaked_mask_boxes` gives `bbox`, the half-open `leaked_bbox` and their union `suggested_enlarged_bbox`. Check any proposed enlargement against protected regions and adjacent patches. Inspect uncovered strokes and artwork at full size, including when the leak list is empty.

With `--risk`, scan the stored project chosen for the upcoming render. Use the working image, current zero-based regions and shared `mask_raw`. No clean or rendered image is required. Use `--input` and a new output directory. `--review`, `--bbox` and an explicit `--grid` are incompatible with this mode. If the project changes, rescan the affected pages.

Select native-resolution candidates for `halo_context`, `broad_art_mask` and `uncovered_dash`. A white near band and a nonwhite far band require corroborating artwork inside the OCR box. A dash may qualify independently in a white balloon. Inspect the source before deciding to protect, shrink, expand or add an erase polygon. Dry-run proposed replacements with ordinary `mask-preview --review`. Enlarge the replacement box to take over connected old mask pixels. Extend the erase polygon locally at missing halo edges and protect hair and balloon outlines.

Use half-open working-image coordinates. Pad the union of the region and any line-extension evidence by 48 pixels. Pack `RAW` and `RAW+MASK` at identical source coordinates with external titles and borders. Return `scanlation.mask-risk-preview.v1` with `columns`, `pages` and `sheets`. Each page identifies its complete project hash, region and selection counts, scan status, unassessed IDs and items. Each item identifies its current region, bounds, reasons and exact sheet tiles.

A zero-region page may omit its mask. A declared invalid mask, or a nonempty region list without a unique usable mask, is an operational error. Apply the inpaint-preview selection, protected-directory, whole-directory publication and exit-code rules. Zero hits succeed with empty sheets. After rendering, run the normal post-QC and `inpaint-preview --rendered` checks on the adopted output. Their independent selection includes checks for fine artwork missed before rendering.

To preserve a logo or hand-drawn effect whose automatic mask extends beyond its OCR lines, use `"polygons": []` in a tight rectangle covering the effect and its mask halo. This clears the whole rectangle. If it touches source text regions, they must all be marked `keep_original`.

New regions added without a style use black text and a thin white outline (`fg_colors=[0,0,0]`, `bg_colors=[255,255,255]`, `stroke_width=0.035`). Explicit style fields take precedence. When replacing lettering, copy the known-good style from the fresh pack and inspect the rendered glyphs. A heavy same-color outline can fill in small Chinese glyphs.

Before a visual repair keep the reviewed PNG, project, clean background and geometry together. Reuse the full font, foreground, outline and spacing style when replacing a small text region. Inspect the new PNG at page size and the affected crops. If the last attempt regresses quality, restore the better matched checkpoint and report the outstanding issue.

### Inpaint preview

Bind naturally ordered working images to their current projects and exactly one sibling `manga_translator_work/inpainted/<stem>_inpainted.*` of a supported format. Reject case-folded stem collisions before selection and reject repeated or missing selected stems. Whole-page preserved originals follow their usual delivery path. With `--rendered`, each selected stem needs one decodable, same-size PNG from the supplied files or recursive directories. For mixed rounds supply the chosen PNGs. Without it, inspect RAW and INPAINTED only.
For each half-open region (floor left/top, ceil right/bottom), use minimum RGB channel and exclude other boxes. Select if clean pixels below 245 reach 2%, below 251 reach 15%, or any box-aligned 32×32 tile has 20 pixels below 245. In unmasked raw pixels (at least 64), the corresponding thresholds are 4% and 18%.
Sample the four raw side bands at [6,22) pixels, without corners, shared mask or boxes. Use sides with at least 64 pixels. Select if three sides have 20% below 245 (two with stroke width ≥0.05), or if 80% of clean pixels and 65% on each of two sides are below 254. Keep regions with fewer than two usable sides or fewer than 64 valid clean pixels. A missing mask selects every region with `mask_unavailable`; reject damaged, ambiguous or wrong-size masks. Uniform 254 or artwork completely erased to white may escape selection. Use single-page `--all` for every current box; inspect unboxed artwork against the source.
Each repeatable `--edits` triple binds the full pack hash, applied page's before hash, working-image hash, apply/post/current marker attempt and an error-free verified post for the current project hash. Only the unique matching applied round contributes; an unapplied pack page alone has no effect. Render writeback may change the project after apply. Include whole refinement rectangles (also empty protection polygons) and four-point erase bounds (inclusive maximum pixel). Match by current geometry, expand single hits, include every intersected region and cover remaining multi-region or standalone edit areas.
Pad by 48 pixels, clip to the page and keep identical RGB source pixels in every column. Sheets up to 1536×2400 continue across pages. Oversize items split in both axes at the same coordinates in every column. Each tile has a 36-pixel external title, 4-pixel column gaps and 4-pixel footer.
Stdout returns `schema`, `columns`, `pages`, `sheets` (path, width, height). Each page retains `page`, `project_sha256`, `region_count`, `selected_region_count`, `edit_only_count`, `edit_evidence` (mode `pixels_only` or `verified` with apply ID), and `items`. Each item gives current zero-based `region_id` (null for an independent edit), `bbox`, `crop_bbox`, `reasons` and `tiles` with one-based `sheet`, absolute `src_bbox`, and `row_y` at the title top.
Use a new directory outside all input, cache and rendered trees, including resolved aliases and file parents. Validate all selected pages before staging and publishing the whole directory. Zero hits yield empty sheets. Success exits 0; operational errors return stderr error JSON and exit 2, argument errors use argparse and exit 2. The command only produces previews; visual acceptance and page receipts remain separate.
