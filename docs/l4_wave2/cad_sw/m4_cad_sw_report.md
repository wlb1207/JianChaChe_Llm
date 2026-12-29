# Wave 2.2 · Native assembly verification

**engineering_release: false**

Each row covers one private SolidWorks 2018 SP0 session. All dimensions are in mm. The first row is the three-part control. Additional rows are complete vehicle assemblies.

| Design | Status | Parts / instances | Net kg | CAD kg | Absolute error % | Rebuild errors / warnings | Open mask | Interferences | Volume mm³ | STEP bytes | Hashes | Wall s |
|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|:--|--:|
| SMOKE_3 | PASS | 3 / 3 | 26.432445 | 26.432444992 | 3.14192560857e-08 | 0 / 0 | 32 | 0 | 0 | 90203 | 4/4 | 35.313 |
| F02 | PASS | 141 / 1378 | 7906.288331 | 7906.288330857 | 1.81055170856e-09 | 0 / 0 | 0 | 0 | 0 | 6305726 | 4/4 | 617.062 |
| M1_L3_STAY_WIDE_45_2M | PASS | 186 / 2438 | 15685.735592 | 15685.735592240 | 1.52853285584e-09 | 0 / 0 | 0 | 0 | 0 | 9750776 | 4/4 | 981.265 |
| M1_L3_FISHBELLY_35_4M | PASS | 270 / 2955 | 18001.217738 | 18001.217737921 | 4.39781544515e-10 | 0 / 0 | 0 | 0 | 0 | 13962403 | 4/4 | 1345.188 |
| C02_DEEP_TWIN_OBS_38M | PASS | 230 / 2668 | 13196.585869 | 13196.585868809 | 1.44781964195e-09 | 0 / 0 | 0 | 0 | 0 | 12554741 | 4/4 | 1142.797 |

The four vehicles contain 9,439 component instances and 827 native part files counted within each design. Their four supervised sessions took 4,086.312 s in total. The controls are excluded from these totals.

## What was checked

- The installed version is 26.100.5031. The COM revision is 26.0.0. Each worker opens only its own empty process. The wall time covers worker startup, modeling, STEP export, readback, native screenshots and shutdown. Graph compilation and publication are separate.
- MMGS is read from the saved documents. CAD uses SI internally. Theoretical mass uses the fabricated solids after drilling. Nested counterbores deduct shared volume once. The independent upstream takeoff uses gross stock before drilling and CAD joint details. A second calculation integrates the local profiles between both end planes, subtracts drilled material by depth and checks the resulting mass against the cut list. The native assembly mass is read separately from the summed part masses.
- Parts retain their actual profile loops. Placements are fixed rigid transforms. A proximity graph checks reachability only. It does not prove load transfer or weld contact.
- The assembly is exported with SaveAs, closed to zero open documents, reopened and activated. The audit reads body boxes and exact support points in transformed world directions. The interference manager includes hidden bodies and excludes coincident touching surfaces. An API error invalidates the run. Counts include all returned entries.
- The four SHA-256 fields cover the structural graph, CAD cut list, upstream physics and manifest. The design ID and release flag are verified separately. The control uses a solid inventory digest in place of a vehicle physics identity.
- All four vehicle graphs were compiled again using their original run paths. Their canonical manifests matched the files used by the native workers. The source digests identify the code at publication. Recompiling a manifest does not rerun a native session.
- The STEP counts are independent text-level checks of BREP entities and assembly usage records. Native interference and mass were measured in SolidWorks. No separate STEP kernel or FE solver was run. This check makes no structural safety or production approval claim.

## Commissioning runs excluded from results

These development attempts preceded the timed fleet preflight. The JSON preserves their error messages and original record hashes. A blank measurement was never counted as a clean result.

| Run | Private PID | Seconds | Reason for exclusion |
|:--|--:|--:|:--|
| 20261229_002541_76988a | 39592 | 47.297 | Revision gate rejected 26.0.0. ExitApp timed out while references were held. Only this private process was terminated. |
| 20261229_002657_d5ac02 | 16096 | 15.969 | Product installation version and COM revision were initially compared as the same field. |
| 20261229_002746_057ba8 | 42984 | 21.984 | The unregistered material library yielded 1,000 kg/m3. The part failed the density check. |
| 20261229_002849_1fc2ac | 45352 | 27.890 | CreateTransform dispatch failed with HRESULT -2147352573 before insertion completed. |
| 20261229_002938_d798b3 | 51036 | 30.359 | The GetExtremePoint wrapper rejected a by-reference double during body readback. |
| 20261229_003028_5d7b42 | 31656 | 32.968 | The geometry checks completed. Full views touched the right image border and were rejected. |
| 20261229_003144_04dfa7 | 31224 | 34.781 | Viewport calibration and repeat rebuild using the corrected frame. Superseded by the timed preflight. |

## Initial smoke and repeat

The three-part run before the vehicle fleet used the graph grammar's vehicle record for its structural identity. Its separate inventory and cut list describe the actual three bodies. The first table row is a live repeat with a dedicated fixture graph and the same cut list. Both original measurements are retained in the evidence.

Preflight ran for 33.687 s with a 180 s limit. It returned 26.432444992 kg, file-open mask 32, 0 rebuild errors, 0 rebuild warnings, 0 interferences and 0 mm³. Its STEP size was 90111 bytes.

## Independent interference control

A separate three-part test deliberately places a G10 probe 2 mm into an I-beam flange across an 80 × 50 mm footprint. Its theoretical intersection is 8,000 mm³. SolidWorks returned 1 interference measuring 8000 mm³. The zero-interference criterion rejected this assembly as expected. The other checks passed. The session took 35.343 s. This sample also verifies 304_SS, 6061-T6 and G10. It is excluded from vehicle totals.

Control assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_014309_8ffe7b\INTERFERENCE_CONTROL_2262dcd6122a\INTERFERENCE_CONTROL.SLDASM`

**File-open warnings**

OpenDoc6 warning bit 32 means NeedsRegen. The readback forces a complete rebuild and checks feature codes afterward. File-open masks remain visible independently of those rebuild results.

## SMOKE_3

The coupon comprises a 160 × 80 × 8 RHS, a steel bearing plate and an 18 mm thick flange with four 22 mm through holes.

| Grade | Parts | Instances | Readback density kg/m³ | Sum of reopened parts kg |
|:--|--:|--:|--:|--:|
| Q355B | 2 | 2 | 7850.000 | 20.780444992 |
| Q460C | 1 | 1 | 7850.000 | 5.652000000 |

Profile integration gives 26.432444992 kg net after deducting 0.214851008 kg of drilled material. The reopened part measurements weighted by instance count sum to 26.432444992 kg.

Readback verified 11 named sketch and extrusion dimensions across 3 part definitions. The material and solid volume checks apply to each definition before save and after reopen.

The measured world bounds are `[[-618.0,-92.0,-91.0],[0.0,80.0,91.0]]` mm. Maximum translation error is 0 mm. The largest per-instance bounds difference is 1.42108547152e-14 mm. Maximum rotation matrix entry error is 0. STEP contains 3 solid definitions and 3 assembly occurrences.

Native assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_014226_5cee3c\SMOKE_3_27e59502d31f\SMOKE_3.SLDASM`

STEP `E:\SolidWorks_CAD_Workspace\exports\wave2_cad_sw\20261229_014226_5cee3c\SMOKE_3_27e59502d31f\SMOKE_3.STEP`

[Isometric](screenshots/SMOKE_3_iso.png) · [Front elevation](screenshots/SMOKE_3_front.png) · [Joint detail](screenshots/SMOKE_3_detail.png)

## F02

Span 17.85 m, uniform, none stays. Webs by zone are root warren, mid warren, outer warren. The graph has 870 nodes and 617 beams. Grades are Q355B.

Upstream gross stock weighs 7906.288331 kg. The detailed stock before drilling weighs 7906.288331 kg. The CAD cut list includes 0 drill operations and 52 instances with mitered ends.

Profile integration gives 7906.288330858 kg net after deducting 0.000000000 kg of drilled material. The reopened part measurements weighted by instance count sum to 7906.288330857 kg.

Readback verified 551 named sketch and extrusion dimensions across 141 part definitions. The material and solid volume checks apply to each definition before save and after reopen.

The measured world bounds are `[[-10645.000000000002,-2960.0,-1040.0],[11005.0,4630.0,1040.0]]` mm. Maximum translation error is 2.22044604925e-13 mm. The largest per-instance bounds difference is 4.93658262712e-07 mm. Maximum rotation matrix entry error is 5.11812814352e-14. STEP contains 141 solid definitions and 1378 assembly occurrences.

Native assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_003329_f3d5fa\F02_288d4d07adb2\F02.SLDASM`

STEP `E:\SolidWorks_CAD_Workspace\exports\wave2_cad_sw\20261229_003329_f3d5fa\F02_288d4d07adb2\F02.STEP`

[Isometric](screenshots/F02_iso.png) · [Front elevation](screenshots/F02_front.png) · [Joint detail](screenshots/F02_detail.png)

## M1_L3_STAY_WIDE_45_2M

Span 45.2 m, haunched_root, spatial_xz stays. Webs by zone are root k_brace, mid x_brace, outer warren. The graph has 1864 nodes and 1344 beams. Grades are Q355B, Q460C.

Upstream gross stock weighs 15685.735592 kg. The detailed stock before drilling weighs 15685.735592 kg. The CAD cut list includes 0 drill operations and 84 instances with mitered ends.

| Grade | Parts | Instances | Readback density kg/m³ | Sum of reopened parts kg |
|:--|--:|--:|--:|--:|
| Q355B | 118 | 1458 | 7850.000 | 8188.863624370 |
| Q460C | 68 | 980 | 7850.000 | 7496.871967870 |

Profile integration gives 15685.735592240 kg net after deducting 0.000000000 kg of drilled material. The reopened part measurements weighted by instance count sum to 15685.735592240 kg.

Readback verified 734 named sketch and extrusion dimensions across 186 part definitions. The material and solid volume checks apply to each definition before save and after reopen.

The measured world bounds are `[[-24500.0,-3510.0000000000005,-1040.0],[24500.0,5399.999999999999,1040.0]]` mm. Maximum translation error is 4.4408920985e-13 mm. The largest per-instance bounds difference is 5.00000169268e-07 mm. Maximum rotation matrix entry error is 4.50750547998e-14. STEP contains 186 solid definitions and 2438 assembly occurrences.

Native assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_003329_f3d5fa\M1_L3_STAY_WIDE_45_2M_46f22a4bfd20\M1_L3_STAY_WIDE_45_2M.SLDASM`

STEP `E:\SolidWorks_CAD_Workspace\exports\wave2_cad_sw\20261229_003329_f3d5fa\M1_L3_STAY_WIDE_45_2M_46f22a4bfd20\M1_L3_STAY_WIDE_45_2M.STEP`

[Isometric](screenshots/M1_L3_STAY_WIDE_45_2M_iso.png) · [Front elevation](screenshots/M1_L3_STAY_WIDE_45_2M_front.png) · [Joint detail](screenshots/M1_L3_STAY_WIDE_45_2M_detail.png)

## M1_L3_FISHBELLY_35_4M

Span 35.4 m, fish_belly, spatial_xz stays. Webs by zone are root k_brace, mid x_brace, outer x_brace. The graph has 1630 nodes and 1175 beams. Grades are 6082-T6, G10, Q355B.

Upstream gross stock weighs 17898.270344 kg. The detailed stock before drilling weighs 18013.124874 kg. The CAD cut list includes 537 drill operations and 84 instances with mitered ends.

| Grade | Parts | Instances | Readback density kg/m³ | Sum of reopened parts kg |
|:--|--:|--:|--:|--:|
| 6082-T6 | 35 | 168 | 2700.000 | 1205.625365600 |
| G10 | 23 | 314 | 1850.000 | 56.019654657 |
| Q355B | 212 | 2473 | 7850.000 | 16739.572717664 |

The transport lengths are 10500.000, 8975.610, 9224.390, 10500.000 mm. The 3 stock joints use 24 drilled end plates and 48 M20 bolts with separate shanks, heads and nuts. The bolt models omit threads. Only removable shanks cross these cut planes (16, 16, 16 respectively). The longest stock item is 9224.390244 mm. All 48 nominal bolt axes match a head, two through holes and a nut in the manifest. Each shank has 1 mm nominal radial clearance in the plates. These are geometry checks in design coordinates. The separate native audit verifies reopened bodies, transforms, mass and interference. No connection capacity or moment-optimal station selection is claimed.

Profile integration gives 18001.217737920 kg net after deducting 11.907136299 kg of drilled material. The reopened part measurements weighted by instance count sum to 18001.217737921 kg.

Readback verified 988 named sketch and extrusion dimensions across 270 part definitions. The material and solid volume checks apply to each definition before save and after reopen.

The measured world bounds are `[[-19050.0,-3429.9999999999995,-1040.0],[20150.000000000004,7000.0,1040.0]]` mm. Maximum translation error is 1.87760917925e-09 mm. The largest per-instance bounds difference is 4.98237568536e-07 mm. Maximum rotation matrix entry error is 4.64073224293e-14. STEP contains 270 solid definitions and 2955 assembly occurrences.

Native assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_003329_f3d5fa\M1_L3_FISHBELLY_35_4M_53824195bf2e\M1_L3_FISHBELLY_35_4M.SLDASM`

STEP `E:\SolidWorks_CAD_Workspace\exports\wave2_cad_sw\20261229_003329_f3d5fa\M1_L3_FISHBELLY_35_4M_53824195bf2e\M1_L3_FISHBELLY_35_4M.STEP`

[Isometric](screenshots/M1_L3_FISHBELLY_35_4M_iso.png) · [Front elevation](screenshots/M1_L3_FISHBELLY_35_4M_front.png) · [Joint detail](screenshots/M1_L3_FISHBELLY_35_4M_detail.png)

## C02_DEEP_TWIN_OBS_38M

Span 38 m, haunched_root, none stays. Webs by zone are root x_brace, mid x_brace, outer x_brace. The graph has 1340 nodes and 964 beams. Grades are 6082-T6, G10, Q355B.

Upstream gross stock weighs 13199.934869 kg. The detailed stock before drilling weighs 13199.934869 kg. The CAD cut list includes 375 drill operations and 52 instances with mitered ends.

With the same graph and the default profile route, offline fabrication produced 2,948 instances. Routing the supplied vector section through stock_custom_profile produced 2,668 instances. The custom cut-list hash matches the native input. The default route was not sent to CAD.

The rail-datum translation is [730.0, 0.0] mm. The upstream layout retains 2 original obstacle references alongside 2 translated polygons. They refer to the same input obstacles. No additional physical obstacles are inferred.

| Grade | Parts | Instances | Readback density kg/m³ | Sum of reopened parts kg |
|:--|--:|--:|--:|--:|
| 6082-T6 | 31 | 160 | 2700.000 | 991.134572905 |
| G10 | 21 | 320 | 1850.000 | 50.095255584 |
| Q355B | 178 | 2188 | 7850.000 | 12155.356040321 |

The L4 custom envelope has 8 section vertices, 2 obstacle polygons and 4 rails. Profile and obstacles were checked against the actual layout after datum translation. Bridge and track references are excluded from the vehicle BOM and internal interference count. This is not a bridge clearance assessment.

Envelope SHA-256 `0d46d4e5d424b57f9782b5623c93d615b7a70dd9d017923e13b50762766555d7`

Profile integration gives 13196.585868811 kg net after deducting 3.349000601 kg of drilled material. The reopened part measurements weighted by instance count sum to 13196.585868809 kg.

Readback verified 860 named sketch and extrusion dimensions across 230 part definitions. The material and solid volume checks apply to each definition before save and after reopen.

The measured world bounds are `[[-17025.000000000004,-3312.6105769230767,-1040.0],[17225.0,5811.999999999999,1040.0]]` mm. Maximum translation error is 8.881784197e-13 mm. The largest per-instance bounds difference is 5.00001078763e-07 mm. Maximum rotation matrix entry error is 4.35207425653e-14. STEP contains 230 solid definitions and 2668 assembly occurrences.

Native assembly `E:\SolidWorks_CAD_Workspace\models\wave2_cad_sw\20261229_003329_f3d5fa\C02_DEEP_TWIN_OBS_38M_87f3426dddb1\C02_DEEP_TWIN_OBS_38M.SLDASM`

STEP `E:\SolidWorks_CAD_Workspace\exports\wave2_cad_sw\20261229_003329_f3d5fa\C02_DEEP_TWIN_OBS_38M_87f3426dddb1\C02_DEEP_TWIN_OBS_38M.STEP`

[Isometric](screenshots/C02_DEEP_TWIN_OBS_38M_iso.png) · [Front elevation](screenshots/C02_DEEP_TWIN_OBS_38M_front.png) · [Joint detail](screenshots/C02_DEEP_TWIN_OBS_38M_detail.png)

## Serial session log

The columns show Windows file timestamps in UTC+08. Each session recorded its live process inventory before launch and after exit. The file timestamps complement the supervisor's monotonic wall timer.

| Design | PID | Event log created | Supervisor record saved | Exit |
|:--|--:|:--|:--|:--|
| SMOKE_3 | 25100 | 2026-12-29T00:32:55.895 | 2026-12-29T00:33:29.298 | ExitApp |
| F02 | 44332 | 2026-12-29T00:33:35.413 | 2026-12-29T00:43:51.958 | ExitApp |
| M1_L3_STAY_WIDE_45_2M | 15820 | 2026-12-29T00:43:56.853 | 2026-12-29T01:00:17.449 | ExitApp |
| M1_L3_FISHBELLY_35_4M | 10344 | 2026-12-29T01:00:23.429 | 2026-12-29T01:22:47.817 | ExitApp |
| C02_DEEP_TWIN_OBS_38M | 18268 | 2026-12-29T01:22:53.095 | 2026-12-29T01:41:54.984 | ExitApp |
| SMOKE_3 | 43868 | 2026-12-29T01:42:27.048 | 2026-12-29T01:43:02.084 | ExitApp |
| INTERFERENCE_CONTROL | 36824 | 2026-12-29T01:43:10.099 | 2026-12-29T01:43:45.187 | ExitApp |

## Process accounting

PID 20820 was already a signaled Windows process object with 0 threads before launch. It is listed separately from live application sessions. Every worker recorded a postflight process inventory.
The exit-code query still returned 259. A zero-time wait returned WAIT_OBJECT_0 and the thread count was zero. The process list therefore still has a pre-existing entry even though there is no running session for this PID.

## Verification files

[Summary CSV](m4_cad_sw_summary.csv) · [Evidence JSON](m4_cad_sw_evidence.json)

Canonical evidence SHA-256 `c39cd73b949b0e2ac1efc711ab44df42d7529fd27c1f0affd9400542e2398906`

The JSON includes native file hashes and the original COM audit. Verify its canonical UTF-8 payload with the evidence_sha256 field omitted. PNG paths in this folder are E-volume hard links to the verified exports.
