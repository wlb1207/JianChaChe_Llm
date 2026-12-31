# Chapter 6 paired drawing benchmark

The [chapter tables](benchmark_results/benchmark_3way_2d.md) and [row-level evidence](benchmark_results/benchmark_3way_2d.json) cover 30 part types and two subassemblies. Each pipeline gets the same 32 ordered identifiers. Every output is research-only with `engineering_release=false`.

The published run pairs native V4 drawings, an isolated [v3.0.2 professional STEP baseline](https://github.com/wyhqyhyyzyq/step-three-view-toolkit/releases/tag/v3.0.2), and freshly compiled V4.1 manufacturing packs. The original sample and reference digests are unchanged. The JSON contains actual observations, artifact hashes, per-target clocks, changed occurrence identifiers and all applicable denominators. The tables cover the entire sample, parts alone and subassemblies alone. Use the per-target rows to distinguish an absent drawing, an unmeasured view and a failed check.

The evidence root on the measurement host is `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\v41_2d_bench`. Native files are in `sw_native_2d\final`. A separate read-only traversal of all 32 saved drawings is in `sw_native_2d\reopen`. Each of four views per sheet resolves to an isolated V4 model. The two template fields resolved through `$PRPSHEET` are `PartNo` and `MaterialGrade`. Eleven source fields were compared with the model, including those without a title-block cell. The nine model blank prefixes in the PDF exports do not persist in reopened read-only sources. A drawing-owned note preserves their meaning on every affected sheet. The test covers saved associations and rebuilds, without driving a dimension change in any sealed model.

The two V4.1 packs in `mfg_packs` cover 6,043 occurrences, including purchased items. Their 664 fabrication drawings each have a separate cut-only DXF. The shop audits check the complete inventory. The paired benchmark has a narrower task. It measures the V4 reference dimensions and requests a separate CNC file for eight eligible items. Five purchased parts have BOM rows only. Neither selected assembly has a manufacturing drawing. In the C02 ladder assembly, four hatch guards and four closure plates changed while the occurrence inventory stayed fixed. The new physical geometry is documented under `guard_fixes` and `visual_qa_montages`. Neither V4.1 proof plate is a native SolidWorks rebuild.

## Reproduce the sample

Run from the checkout root in Windows PowerShell with Python 3.10 or later. The harness uses the standard library and the repository's existing neutral-language guard. The default inventory is the pair of `docs/v4_flagships/*_sw_readback.json` files. Dry runs never launch a process or inspect pipeline outputs.

```powershell
$ch = 'ThesisExperiments\Ch6_Associative2DDrawing'
$tool = Join-Path $ch 'benchmark_3way_2d.py'
python -B -X utf8 $tool --dry-run --sandbox-dir 'E:\AntigravityData\sandbox_step3view'
pytest ThesisExperiments/Ch6_Associative2DDrawing/ -q
```

The default report directory is `.build_out/benchmark` under this chapter. Repeated `--manifest` arguments can specify files or directories. A `v4_cad_bundles.json` argument selects its sibling readbacks. Explicitly supplying the compiled manifests adds finished geometry, occurrence IDs, manufacturing attributes and assembly extents. A neighboring `package.json` supplies the assembly tree after verification of its seal and source manifest. Keep drawings and receipts in their original evidence directories.

The following commands use the original sealed inputs and verified receipts on the measurement host. The first command replays the two internal paths without starting CAD. The second reruns the external converter serially in its own workspace and therefore produces new timings. Choose an unused output folder for a new run. Neither command modifies an original CAD document or the published tables.

```powershell
$cad = 'E:\SolidWorks_CAD_Workspace'
$base = Join-Path $cad 'exports\r2_flagships\v41_2d_bench'
$py = Join-Path $cad '.venv\Scripts\python.exe'
$env:TEMP = Join-Path $cad 'tmp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONUTF8 = '1'
$inputs = @('--manifest', 'docs\v4_flagships')
foreach ($id in 'M1', 'C02') {
    $source = (Get-Item -Path "$cad\exports\r2_flagships\v4prod\$id*\manifest.json").FullName
    $inputs += @('--manifest', $source, '--semantic-manifest', "$base\ir\$id\manifest.json")
    $inputs += @('--semantic-dir', "$base\mfg_packs\$id")
}
$inputs += @('--native-manifest', "$base\sw_native_2d\final\associative_2d_manifest.json")
$inputs += @('--native-reopen', "$base\sw_native_2d\reopen\drawing_reopen.json")
& $py -B $tool @inputs --out-dir "$base\benchmark\internal-replay"
if ($LASTEXITCODE -ne 0) { throw 'Internal evidence did not verify' }
& $py -B $tool @inputs --sandbox-dir 'E:\AntigravityData\sandbox_step3view' --sandbox-cli adapter.py --out-dir "$base\benchmark\new-run"
```

The local `scripts\run_sw.py` runner kept the native job in one SolidWorks 2018 STA. It called the chapter exporter for the fixed sample, preloaded isolated assembly references and measured transformed component B-Reps. Native PDF text was independently checked against the saved property and dimension records. The scored batch excludes development trials and STEP preparation. Their original timestamps and SHA-256 file comparisons are retained separately in the host evidence directory.

The external archive SHA-256 is `4928ffcb0fb349ae26d9019ff931ef7ef2e042074c4e903bbb95e4697c41a2cc`. Only the separate sandbox contains the distribution, adapter, Python environment, input STEP files, pilot conversions and raw per-target outputs. The adapter invokes `project.py --auto professional` using the installed CLI entry point with one processor available. It preserves the original main sheet and any supplemental sheets. Main-sheet measurements use the finalized DXF, mapping visible handles through the converter's view inventory. The sidecar carries measured DXF lengths and layout boxes plus source and output digests. The STEP solid count is recorded as input context. Assemblies require an independent component count from the drawing. The reported converter clock includes CLI execution, and the table's external clock also includes the wrapper and measurement extraction.

The postprocessor rechecks the V4.1 manifest against the complete manufacturing directory before pairing. It verifies occurrence identifiers, graph identity, placement, material, original shape fields, holes, semantic dimensions, quantity and CNC applicability. Changed parts are rejected. Changed assembly members are listed for traceability and prevent scoring a revised assembly as an unchanged drawing. The source and revised seals both remain in the report. Optional `timings.json` must cover every drawing of the corresponding sealed package. These per-drawing clocks cover first generation of geometry, CNC DXF, annotated DXF, SVG and PDF. Each full-package time includes shared inventory, writes and internal checks. Clock scopes differ across paths, so the totals cannot establish a speedup.

The ordered selection SHA-256 is `8bd3e31637214a6482f37b823dbc2459d5dddd568db328dcf3c52b0816c1dac7`. The reference digest additionally covers the measured or modeled quantities used in scoring. It changes when richer evidence is supplied. Do not pool runs with different reference digests.

## Pairing and evidence

- The eight part quotas are 4 mitered chords, 5 diagonals, 4 splice flanges, 2 gussets, 5 ladder or safety members, 4 running-gear items, 4 grating members and 2 buffers or brackets. One safety assembly and one splice assembly complete the sample. Excluded and reference-only items are ineligible. Within each stratum selection favors distinct kinds, representative safety and wheel components, balanced design counts and finally lexical target ID. A repeated key or source digest cannot fill another slot. An undersized stratum stops the run.
- `sw_native_associative` reads archived `--native-manifest` receipts. Each sheet must identify the design and part, carry the matching V4 seal when available and identify nonempty SLDDRW, DWG and PDF artifacts with successful saves. When present, SHA-256 values are verified on the local files. A plan alone is rejected. Native view outlines serve layout checks. Geometry uses independently projected visible vertices divided by each view's scale. The visible assembly component count uses the union of instance names across views. Silhouettes without usable vertices can leave geometry unmeasured.
- `semantic_ir_mfg_pack` accepts repeated `--semantic-dir` paths, either individual packs or a directory of design-specific folders. It reads `drawing_index.json` when available, matching `part_keys` and `part_nos` to `mfg_drawing_id` and checking group quantities and occurrence IDs. Without the index the DXF stem must match a key or part number, optionally after a family prefix. The reader checks the pack seal and file digests when supplied. Drawings belong in `part_drawings` and cut paths in `plates_cnc`. Tables are `cut_list.csv` and `purchased_bom.csv`.
- `external_step_3view_sandbox` is strictly optional. The checkout contains no toolkit code. Only an explicitly supplied, disjoint `--sandbox-dir` can host the executable, STEP files and temporary outputs. An absent executable yields `UNAVAILABLE_IN_SANDBOX`. An absent source yields `MISSING_STEP_INPUT`. Outside dry runs, supplying a sandbox containing the CLI enables execution. The adapter calls a local `step-three-view-toolkit` executable or `--sandbox-cli` entry with `--input <sandbox>/inputs/<design_id>/<key>.step --output <temporary-directory>/views.dxf`. The input suffix `.stp` is also recognized. Use an external wrapper for a different CLI contract. The subprocess runs without a shell in its own temporary directory with a 120-second timeout. Directory isolation assumes a trusted executable and supplies no operating-system security boundary.

ASCII DXFs use millimetres. Label orthographic geometry on `FRONT`, `TOP` and `RIGHT` layers or `VIEW1` through `VIEW3`. DXF `DIMENSION` records can supply measured extension points or a group 42 value. Numeric text on dimension layers and explicit thickness callouts are recognized. Block definitions are not counted again as placed entities.

A separate measurement tool may put a sibling JSON observation next to a DXF. It must carry the exact `target_id`, `pipeline` and boolean `engineering_release=false`. Optional fields are `views_mm` as three width-height pairs, `body_count`, `dimensions_mm` as named values, `dimension_values_mm` as additional independent values, `properties`, `quantity`, `bom_counts`, `view_boxes_mm` and `text_boxes_mm` as left-bottom-right-top rectangles, and `wall_time_sec`. Supply measurements only. The harness computes pass/fail and never reads precomputed scores. Keep conversion and measurement times separate when the converter exposes them. The harness times the entire external adapter process.

## Scoring

| Metric | Numerator and denominator |
|---|---|
| `geometry_fidelity_pass_rate` | Targets matching all three reference extents within 0.25 mm per measured coordinate, divided by evaluable targets. Match the three projected pairs independent of order and rotation. A true-size plate face or axial template needs the remaining axis from its own explicit section callout. Assemblies also need the expected component count. This tests envelope fidelity, without proving complete shape equivalence. |
| `dimension_completeness_rate` | Matched semantic millimetre dimensions divided by required dimensions, pooled over all assessed drawings. The same 0.25 mm tolerance applies. Each displayed dimension can satisfy one requirement. A padded machining blank cannot stand in for a finished extent. |
| `text_or_view_overlap_rate` | Targets with any positive-area overlap divided by targets with layout evidence. Lower is better. The row identifies measured boxes, estimated DXF text bounds, or native view outlines and title-block interference. Touching edges are allowed. Native view checks alone cannot establish text clearance. |
| `bom_property_consistency_rate` | Consistent records divided by targets with a BOM or property-check obligation. Match identity, material, quantities and comparable V4 attributes. Cut rows also require applicable section, cut angles, weld, coating, stock length and clause IDs. Assemblies require exact component quantities. Native sheets need resolved PartNo and MaterialGrade links. |
| `cnc_purity_rate` | Clean, nonempty, closed cutting files divided by eligible targets. The two flagships use eight drilled plates, including hooks and buffer brackets. Text, dimension records and open contours fail. Drill locations and diameters have a separate diagnostic. |
| `wall_time_sec` | Sum of observed per-target generation times, with the number of timed targets. External measurements include process startup. Dry runs and missing clocks have no timing. |

Unavailable evidence is JSON `null` and a dash in Markdown. A declared but missing drawing fails required geometry and dimension checks. A pack containing only legacy tables is scored for BOM properties alone. Each summary includes status counts, numerators and denominators, with separate part and assembly breakdowns.

## Plan V4 title blocks without CAD

```powershell
$source = 'docs\v4_flagships\M1_L3_FISHBELLY_35_4M_sw_readback.json'
python -B -X utf8 (Join-Path $ch 'sw_associative_2d_exporter.py') --plan-only --v4-manifest $source --target SubAsm_07_Splice_Bolts_J01 --out-dir (Join-Path $ch '.build_out\plan')
```

Use a compiled manifest for all eleven V4 part fields. Repeat `--target` to select keys, part numbers or assembly names. Supply the isolated model root with `--model-root` to rebase native references. A `--brep-json` file may provide `{"parts":{"beam":{"measured_length_mm":6975}}}`. A measured length overrides the filename, including when a part becomes shorter. Model paths retain their original names. The plan records `$PRPSHEET:"PartNo"` and the other field expressions. A drawing-only `$PRP` fallback remains unverified. A live receipt can only verify links after model property readback, sheet view selection, rebuild and displayed-value checks.

## Local WPF acceptance

The two .NET projects use the local NuGet cache and the existing 30.5.1 interop reference assemblies. When the checkout lacks `packages`, point the process-local `AssemblySearchPaths` at the two existing interop `lib` folders, retaining the standard MSBuild search tokens. No native application is needed. The Python interpreter configured for the desktop bridge must be able to import the local facade.

```powershell
$env:JC_M4_OFFLINE = '1'
$env:JC_RAG_ISOLATED_CAD = '1'
$env:JC_DISABLE_WEB_FALLBACK = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
dotnet build LlmWpfPrototype/LlmWpfPrototype.csproj --no-incremental
if ($LASTEXITCODE -ne 0) { throw 'App build failed' }
dotnet build Tests/RagEntryChecks/RagEntryChecks.csproj --no-incremental
if ($LASTEXITCODE -ne 0) { throw 'Test build failed' }
& '.\Tests\RagEntryChecks\.build_out\bin\Debug\net8.0-windows\RagEntryChecks.exe'
```

The default run isolates the two WPF render checks in separate STA processes. Stage 29 uses fixtures. Stage 30 enables local Python stdio in its child process for `adjudicate-norms` only. It checks the three project profiles, a blocked 900 mm guard-height request and C2, C3, C4, C5 and CX selections. A profile-only engine must echo the matching canonical receipt and the UI must disclose the omitted ISO label. Each render check writes a 144 DPI `layout.json` and PNGs in its reported verification directory.
