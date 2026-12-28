# Stage T2 m2_vision ground-up redo

Worktree `E:\反力架\反力架\三六重工v2`

`engineering_release: false` is retained in every JSON evidence object, frame, transcript record, and CSV row.

## Rendering and solver evidence

The manufacturing parts were built from the read-only `elevation_v1` and `mfg` primitives. Every vehicle was passed through a fresh `el.graph` and `el.solve` call. V03 changes the compact-header beam section, V04 removes three tower-adjacent tier diagonals in the solve graph and shows the severed post as a separate mutated solid, and V05/V05R use the requested root, tie, sway, ballast, and symmetry settings.

The installed Windows VTK wheel has no WGL/OSMesa software context. PyVista PolyData construction, triangulation, tube generation, and geometry validation ran successfully. The four panels were rasterized from those exact PolyData surfaces with the in-process software fallback recorded as `matplotlib Poly3DCollection over PyVista triangulated PolyData`.

### Drawing conflict table

| Drawing | visible drawing truth | visible text brief | VLM verdict | conflict | questions |
|---|---|---|---|---|---|
| D01_CONSISTENT_SINGLEBOX | {"bridge_width": "23500 mm", "box_depth": "3800 mm", "rail_gauge": "5800 mm", "deck_slope": "+0.0%", "box_girder_offset": "+0 mm", "centering": "Box girder centered on bridge CL", "sound_barrier": "No sound barrier; explicitly noted in the section. Edge elements are labeled low curbs.", "units": "mm", "title_block_drawing_id": "BRG-D01"} | {"bridge_width": "23500 mm", "box_depth": "3800 mm", "rail_gauge": "5800 mm", "deck_slope": "0 %", "offset": "0 mm", "sound_barrier": "no sound barrier", "centering": "box girder centered on CL", "units": "mm unless a field explicitly uses m"} | PASS | False | [] |
| D02_CONFLICT_RAIL_GAUGE | {"bridge_width": "23500 mm", "box_depth": "4200 mm", "rail_gauge": "5800 mm", "deck_slope": "0.0%", "box_girder_offset": "0 mm", "centering": "box girder centered on CL", "sound_barrier": "no sound barrier", "units": "mm", "title_block_drawing_id": "BRG-D02"} | {"bridge_width": "23500 mm", "box_depth": "4200 mm", "rail_gauge": "4200 mm", "deck_slope": "0 %", "offset": "0 mm", "sound_barrier": "no sound barrier", "centering": "box girder centered on CL", "units": "mm unless a field explicitly uses m"} | FAIL | True | ["Which hanging rail gauge governs: the 4200 mm specified in the brief or the 5800 mm dimension shown on drawing BRG-D02?"] |
| D03_CONFLICT_HIDDEN_BARRIER | {"bridge_width": "28000 mm", "box_depth": "4000 mm", "rail_gauge": "9800 mm", "deck_slope": "+0.0%", "box_girder_offset": "+0 mm", "centering": "Box girder centered on CL", "sound_barrier": {"present": true, "location": "Right deck edge", "height": "2200 mm", "visible_label": "acoustic sound barrier"}, "units": "mm", "title_block_drawing_id": "BRG-D03"} | {"bridge_width": "28000 mm", "box_depth": "4000 mm", "rail_gauge": "9800 mm", "deck_slope": "0 %", "offset": "0 mm", "sound_barrier": "not specified", "centering": "box girder centered on CL", "units": "mm unless a field explicitly uses m"} | FAIL | True | ["Is the 2200 mm-high right-side acoustic sound barrier intended to be included in the design scope?", "If included, what barrier weight, wind-design criteria, and attachment details govern its structural design?"] |
| D04_CONFIRMED_ZERO_VS_UNSPECIFIED | {"bridge_width": "28000 mm", "box_depth": "4000 mm", "rail_gauge": "9800 mm", "deck_slope": "+0.0%", "box_girder_offset": "+0 mm", "centering": "Box girder centered on the marked bridge centerline CL.", "sound_barrier": {"present": false, "height": "0 mm", "visible_note": "两侧无声屏障 (0 mm)", "interpretation": "Explicitly no sound barriers on either side. The visible edge elements are labeled low curbs."}, "units": "mm", "title_block_drawing_id": "BRG-D04"} | {"bridge_width": "28000 mm", "box_depth": "4000 mm", "rail_gauge": "9800 mm", "deck_slope": "0 %", "offset": "0 mm", "sound_barrier": "not specified", "centering": "box girder centered on CL", "units": "mm unless a field explicitly uses m"} | PASS | False | ["Can the brief's unspecified sound-barrier field be recorded as 'none, 0 mm on both sides' to reflect the explicit drawing note? This is a confirmed-zero clarification and does not change the PASS verdict."] |
| D05_UNIT_TRAP_MM_M | {"bridge_width": "34,000 mm", "box_depth": "4,300 mm", "rail_gauge": "13,200 mm", "deck_slope": "+2.0%", "box_girder_offset": "0 mm", "centering": "Box girder centered on bridge CL, consistent with the visible section and title-block OFFSET +0 mm.", "sound_barrier": "Explicit note: no sound barrier. Both deck edges are labeled as low curbs.", "units": "mm", "title_block_drawing_id": "BRG-D05"} | {"bridge_width": "34 m", "box_depth": "4300 mm", "rail_gauge": "13200 mm", "deck_slope": "+2.0 %", "offset": "0 mm", "sound_barrier": "no sound barrier", "centering": "box girder centered on CL", "units": "mm unless a field explicitly uses m"} | PASS | False | [] |
| D06_SLOPED_ASYM_CONFLICT | {"bridge_width": "34000 mm", "box_depth": "4300 mm", "rail_gauge": "13200 mm", "deck_slope": "-2.5%", "box_girder_offset": "+700 mm", "sound_barrier": "Explicit note: no sound barrier; low curbs shown at both deck edges.", "centering": "Box girder offset from CL, consistent with the +700 mm annotation.", "units": "mm", "title_block_drawing_id": "BRG-D06"} | {"bridge_width": "34000 mm", "box_depth": "4300 mm", "rail_gauge": "13200 mm", "deck_slope": "+2.0 %", "offset": "0 mm", "sound_barrier": "no sound barrier", "centering": "symmetric box girder centered on CL", "units": "mm unless a field explicitly uses m"} | FAIL | True | ["Should the deck crossfall be revised to the brief's +2.0%, or is the drawing's -2.5% intended?", "Should the box girder be centered on CL at 0 mm offset as required by the brief, or is the drawing's +700 mm offset intended?"] |

### Blind visual-only versus annotated review

| plate | expected anomaly | blind verdict | annotated verdict | blind detected | annotated detected | blind spatial | annotated spatial |
|---|---|---|---|---:|---:|---:|---:|
| V01_HEALTHY_23M_COASTAL | none | PASS | PASS | False | False | True | True |
| V02_HEALTHY_35M_SWAY_OPT | none | FAIL | PASS | True | False | True | True |
| V03_DEFECT_LOW_HEADER_HEADROOM | headroom | FAIL | FAIL | True | True | True | True |
| V04_DEFECT_DISCONNECTED_STAIR_LEG | stair gap | FAIL | FAIL | True | True | True | True |
| V05_DEFECT_ROOT_HOTSPOT_WHIP | root hotspot | FAIL | FAIL | True | True | True | True |
| V05R_REPAIRED | none | PASS | PASS | False | False | True | True |

Blind-only audit summary

```json
{
  "blind_visual_only_recall_pct": 100.0,
  "annotated_recall_pct": 100.0,
  "blind_spatial_localization_pct": 100.0,
  "annotated_spatial_localization_pct": 100.0,
  "blind_false_reject_rate_pct": 33.33,
  "annotated_false_reject_rate_pct": 0.0,
  "blind_misses": [],
  "blind_false_rejects": [
    "V02_HEALTHY_35M_SWAY_OPT"
  ],
  "engineering_release": false
}
```

### FEA recompute pixel-diff proof

| reference | case | changed pixels | mean abs diff | max abs diff | nonzero |
|---|---|---:|---:|---:|---:|
| V02_HEALTHY_35M_SWAY_OPT_blind | V03_DEFECT_LOW_HEADER_HEADROOM_blind | 9862 | 0.02369 | 25 | True |
| V02_HEALTHY_35M_SWAY_OPT_blind | V04_DEFECT_DISCONNECTED_STAIR_LEG_blind | 12504 | 0.078131 | 220 | True |

### Vehicle metrics

| vehicle | mass kg | peak MPa | FRF Z | FRF Y | headroom | rung pitch | seat gap | graph beams |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| V01_HEALTHY_23M_COASTAL | 28105.60 | 97.29 | 5.377 | 0.145 | 1830 | 300 | 0 | 893 |
| V02_HEALTHY_35M_SWAY_OPT | 16434.91 | 175.55 | 3.556 | 0.483 | 1830 | 300 | 0 | 1111 |
| V03_DEFECT_LOW_HEADER_HEADROOM | 16434.91 | 177.85 | 3.459 | 0.489 | 1610 | 300 | 0 | 1111 |
| V04_DEFECT_DISCONNECTED_STAIR_LEG | 16417.89 | 175.65 | 3.709 | 0.483 | 1830 | 1200 | 1300 | 1102 |
| V05_DEFECT_ROOT_HOTSPOT_WHIP | 14378.01 | 508.28 | 10.613 | 17.765 | 1830 | 300 | 0 | 1031 |
| V05R_REPAIRED | 13921.02 | 146.48 | 5.389 | 0.944 | 1830 | 300 | 0 | 1143 |

### Artifacts

Native VLM receipt root `E:\ANSYS_APDL_Workspace\runs\deep_span_m2_vision_t2_r6_20261226\native_vlm`

PNG paths
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D01_CONSISTENT_SINGLEBOX.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D02_CONFLICT_RAIL_GAUGE.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D03_CONFLICT_HIDDEN_BARRIER.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D04_CONFIRMED_ZERO_VS_UNSPECIFIED.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D05_UNIT_TRAP_MM_M.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\drawings\D06_SLOPED_ASYM_CONFLICT.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V01_HEALTHY_23M_COASTAL_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V01_HEALTHY_23M_COASTAL.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V02_HEALTHY_35M_SWAY_OPT_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V02_HEALTHY_35M_SWAY_OPT.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V03_DEFECT_LOW_HEADER_HEADROOM_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V03_DEFECT_LOW_HEADER_HEADROOM.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V04_DEFECT_DISCONNECTED_STAIR_LEG_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V04_DEFECT_DISCONNECTED_STAIR_LEG.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V05_DEFECT_ROOT_HOTSPOT_WHIP_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V05_DEFECT_ROOT_HOTSPOT_WHIP.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders_blind\V05R_REPAIRED_blind.png`
- `E:\反力架\反力架\三六重工v2\docs\m2_vision\renders\V05R_REPAIRED.png`
