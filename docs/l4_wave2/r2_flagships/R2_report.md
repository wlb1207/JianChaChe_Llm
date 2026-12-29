# R2 · Two bridge inspection vehicles

**For native inspection only. Engineering release is false.**

The two selected designs pass R1 geometry and the signed M2 structural gates. Both pass the native matched hollow-section-property benchmark. The separate geometric HREC model exceeds the 5% M1 broadband agreement target. That discrepancy and the DFM angle flags remain open. The C02 cubic sensitivity run was rejected and is identified below.

[Compare the 20 native views](R2_inspection.html) · [Machine-readable evidence](r2_flagships_evidence.json) · [All native comparisons](ansys_vs_m2.csv)

## R1 design selection

M1 retains the insulated 6082-T6 walkway. The C02 raw seed and the selected Level 3 design share the same bridge polygon, obstacles and locked interface. The four rail centres are at −8,515, −3,325, 1,865 and 7,055 mm in the R1 frame. All three C02 web zones use in-plane X bracing. The selected design uses spatial stays, the steel walkway, lower and sway bracing and zero added ballast.

C02 has a nominal span parameter of 38,000 mm. Its eight-vertex outer contour covers 30,450 mm in X, from -15,125 to +15,325 mm after the original +730 mm translation. The supplied R1 section is an exterior prism. It contains no inferred internal cells. R1 includes two offset obstacle contours and the two original rectangles. They are preserved as four reference occurrences. Their ownership requires review before release.

| C02 | Peak | Minimum rail kN | Minimum seat kN | Mass kg |
|---|---:|---:|---:|---:|
| [Raw R1 seed](raw_m2.json) | 13.878598300 | -19.205335149 | -9.604583083 | 12852.352606 |
| [Selected R1](custom_m2.json) | 4.591501449 | 11.456983335 | 5.631591621 | 14094.735858 |

The selected design adds 1242.383 kg (9.667%) and reduces the 2% peak by 66.917%. Both minimum reactions change sign.

The existing champion table contained no C02 entry. The first available search recipe produced a peak of 6.571065362. The selected recipe is record 48 of [the 65 preliminary screening records](C02_candidate_screen.csv). 38 rows cleared that preliminary screen. Rows 49, 56, 58, 59, 62 had lower preliminary mass and peak. Only the selected C02 recipe advanced through the full combination of signed geometric stiffness, OCCT, ANSYS and SolidWorks checks. Those other rows remain unqualified. This stage establishes feasibility without a claim of optimality.

`ballast_0 → portal_stays_spatial_xz → stay_section_79x59x5 → framing_haunched_root → root_depth_delta_180 → web_topology_x_brace → root_160 → mid_140 → outer_120 → leg_140 → tie_100 → web_8 → bottom_all → bottom_zones_all → sway_12 → sway_zones_all → seat_25 → header_280 → tower_clash_clearance_on → deck_Q355B`

| R1 check | M1 | C02 raw | C02 selected |
|---|---:|---:|---:|
| Peak normal stress, MPa | 136.68735432 | 130.51053733 | 144.47395162 |
| Peak utilization | 0.59146410 | 0.56473621 | 0.62515773 |
| Arm ratio | 0.37426992 | 0.37418305 | 0.40761383 |
| Bay ratio | 0.03580848 | 0.04146843 | 0.19771686 |
| Nominal overturning factor | 4.25263401 | 5.04237175 | 5.53062895 |
| 105% factor | 4.05331409 | 4.80737374 | 5.27213028 |
| Parked factor | 99.40625722 | 112.38269945 | 142.16919040 |
| Consistent K_G multiplier | 10.27251822 | 17.05314196 | 21.10685492 |

See [M1 mechanics and DFM](fish_m2.json), [C02 mechanics and DFM](custom_m2.json), [M1 STEP readback](fish_occt.json) and [C02 STEP readback](custom_occt.json).

## Native verification

Both models use the locked R1 geometry and net cut inventory. Each full deck solves 216 signed static cases and 216 prestressed buckling states, with 36 walking and 12 braking modes. The absolute percentage difference is 100 × |M2 / native − 1|. [Full precision for each comparison](ansys_vs_m2.csv) is retained.

### Matched cross-code benchmark

The following results use the same integrated hollow-section properties in both solvers. BEAM188 uses quadratic interpolation and the original per-beam density multiplier. The ASEC inputs are computed from the original HREC width, height and uniform wall. They include net area, both bending inertias and the thin-wall torsion constant. The native deck keeps the material modulus and Poisson ratio, sets kGA to GA/2 in each direction and uses an unstressed linear modal basis. ANSYS retains its distributed mass matrix. M2 lumps member mass at its ends. The peak uses the larger response from the two landings and the Y and Z directions. A separate diagnostic recomputes the response from the first 18 binary modes on M2’s grid.

Normal stress comes from axial force and both bending moments at each end of every native beam, using the hollow section moduli and all four corner combinations. The critical multiplier is the lowest positive native buckling root over all signed cases. The full list of signed comparisons is stored with each run.

| Quantity | M1 M2 | M1 native | Δ % | C02 M2 | C02 native | Δ % | Limit % |
|---|---:|---:|---:|---:|---:|---:|---:|
| MTOT,X · kg | 17769.683609198 | 17769.683610530 | 7.5013e-09 | 14094.735858236 | 14094.735858144 | 6.5246e-10 | < 0.0001 |
| f₁ · Hz | 0.508238284 | 0.508398668 | 0.031547 | 0.676365037 | 0.676689008 | 0.047876 | < 2 |
| f₂ · Hz | 1.306354453 | 1.308719034 | 0.180679 | 1.948208919 | 1.956216013 | 0.409315 | < 2 |
| f₃ · Hz | 1.764378969 | 1.768655648 | 0.241804 | 2.282807268 | 2.288106025 | 0.231578 | < 2 |
| 1.35–3.30 Hz peak · 2% damping | 3.070986149 | 3.212406481 | 4.402317 | 4.591501449 | 4.638718530 | 1.017891 | < 5 |
| Peak normal stress · MPa | 136.687354319 | 136.687354740 | 3.0791e-07 | 144.473951617 | 144.473949110 | 1.7358e-06 | < 5 |
| Live arm · mm | 12.015935690 | 12.015935691 | 5.693e-09 | 10.355429433 | 10.355429434 | 1.743e-08 | < 5 |
| Live bay · mm | 0.653504777 | 0.653504777 | 2.313e-09 | 1.282688158 | 1.282688158 | 1.2456e-08 | < 5 |
| Live arm / limit | 0.374269917 | 0.374269917 | 5.693e-09 | 0.407613833 | 0.407613833 | 1.743e-08 | < 5 |
| Live bay / limit | 0.035808481 | 0.035808481 | 2.313e-09 | 0.197716864 | 0.197716864 | 1.2456e-08 | < 5 |
| Minimum rail · kN | 59.959427358 | 59.959427349 | 1.4993e-08 | 11.456983335 | 11.456983333 | 1.2533e-08 | < 5 |
| Minimum seat · kN | 26.796587654 | 26.796587637 | 6.2239e-08 | 5.631591621 | 5.631591617 | 5.3926e-08 | < 5 |
| Consistent K_G / ANTYPE,BUCKLE | 10.272518224 | 10.059972059 | 2.112791 | 21.106854919 | 20.258552162 | 4.187381 | < 10 |

### Driving frequencies and directional response

These values are the R1 frequency-response metric at 2% damping. The main comparison uses the native 36-mode sweep. The two right-hand columns also evaluate the saved native modes on M2’s own grid. The M1 peak is at the lower band edge. The C02 peak lies near the third mode.

| Vehicle | Axis | M2 peak | Drive Hz | Native peak | Drive Hz | Landing | Native 18 on M2 grid | Native 36 on M2 grid |
|---|---|---:|---:|---:|---:|---|---:|---:|
| M1_L3_FISHBELLY_35_4M | Z | 3.070986149 | 1.350000 | 3.212406481 | 1.350000 | left | 3.213811720 | 3.212406481 |
| M1_L3_FISHBELLY_35_4M | Y | 0.375817267 | 3.300000 | 0.374730693 | 3.300000 | right | 0.374544349 | 0.374730693 |
| C02_DEEP_TWIN_OBS_38M | Z | 4.591501449 | 2.288250 | 4.638718530 | 2.293475 | left | 4.639566269 | 4.638724209 |
| C02_DEEP_TWIN_OBS_38M | Y | 0.335011544 | 3.300000 | 0.336611632 | 3.300000 | right | 0.334487299 | 0.336611632 |

### Buckling by signed case

The design comparison uses the minimum positive root over the 216 cases in each solver. The [state-by-state comparison](signed_buckling.csv) also pairs roots from the same load and settlement. Both governing multipliers agree to within 6%. Individual non-governing states have larger differences.

| Vehicle | M2 controlling state | Native controlling state | Highest same-state Δ % | Cases ≥ 10% |
|---|---|---|---:|---:|
| M1_L3_FISHBELLY_35_4M | `0.4/105LC6RW-1S-1` | `-0.4/105LC6RW-1S-1` | 9.5077603 | 0 |
| C02_DEEP_TWIN_OBS_38M | `0.4/105LC6RW-1S-1` | `0.4/105LC6RW-1S-1` | 10.8893834 | 6 |

For M1, opposite settlements of the same load combination give nearly identical minimum roots. For C02, the following non-governing states exceed 10% and remain open.

| State | M2 | Native | Δ % |
|---|---:|---:|---:|
| `0/BRAKE-1D` | 92.49272919 | 103.73106365 | 10.83410702 |
| `0/ASYNC+1D` | 74.55764583 | 67.70366973 | 10.12349276 |
| `0.4/BRAKE-1D` | 92.55997399 | 103.71509952 | 10.75554628 |
| `0.4/ASYNC+1D` | 74.00480775 | 67.21708818 | 10.09820532 |
| `-0.4/BRAKE-1D` | 92.42552625 | 103.71999411 | 10.88938345 |
| `-0.4/ASYNC+1D` | 74.96594719 | 68.08298494 | 10.10966580 |

### Sensitivity to assumed damping

The R1 gate specifies 2% damping. These are the 36-mode maxima across both axes and both landings over 1.35–3.30 Hz for the same native integrated sections.

| Vehicle | 1% | 2% (gate) | 3% | Density cards |
|---|---:|---:|---:|---:|
| M1_L3_FISHBELLY_35_4M | 3.63570707 | 3.21240648 | 2.74969624 | 82 |
| C02_DEEP_TWIN_OBS_38M | 9.07084448 | 4.63871853 | 3.19356671 | 89 |

C02 exceeds 6.0 at 1% damping. Actual damping needs measurement before any operational conclusion can be drawn. The comparison uses the original 2% requirement.

The offline verifier regenerates the deck bytes from R1, checks the density card assignments and load cases against the retained solver input, and reconstructs the comparison from the RST extraction records and the native MTOT,X output.

### Geometric-section checks and diagnostic history

The original HREC calculation retains the native section mesh, rated prestress and the solver’s section stiffnesses. The independent cubic HREC study uses a linear modal basis and GA/2 shear. These results are reported separately because the response at the lower band edge is sensitive to small shifts of the second mode. A successful property-level comparison leaves any HREC difference open for engineering review.

| Vehicle | Study | f₂ Hz | Peak | Δ % | λcr | Exit | Errors | Warnings | Archived | Pending | Failed comparisons |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| M1 | [HREC, rated](fish_native.json) | 1.31295575 | 3.41116072 | 9.972399 | 10.20594107 | 0 | 0 | 0 | 4 | 0 | peak |
| M1 | [HREC, cubic](fish_paired.json) | 1.31723496 | 3.74472589 | 17.991697 | 10.20503208 | 0 | 0 | 0 | 4 | 0 | peak |
| M1 | [RHS integrals](fish_integrated.json) | 1.30871903 | 3.21240648 | 4.402317 | 10.05997206 | 0 | 0 | 0 | 2 | 0 | None |
| C02 | [HREC, rated](custom_native.json) | 1.94987261 | 4.63293171 | 0.894256 | 20.39552577 | 0 | 0 | 0 | 4 | 0 | None |
| C02 | [RHS integrals](custom_integrated.json) | 1.95621601 | 4.63871853 | 1.017891 | 20.25855216 | 0 | 0 | 0 | 2 | 0 | None |

The [C02 cubic diagnostic](custom_cubic_rejected.json) exited 0 with 0 errors and 221 warnings about a coefficient ratio exceeding 10⁸. The standard solver check rejected that study. Its completed binary results and the unchanged logs were retained for traceability. It contributes no acceptance metrics.

The v18 command layout is documented in the [section data reference](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_SECDATA.html) and the [section shear controls](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_SECCONTROL.html). The local 18.0 executable, decks, counts, RST hashes and WLB receipts provide the execution evidence.

The [M1 modal projection](fish_projections.json) and [C02 modal projection](custom_projections.json) evaluate the original native eigenvectors on the M2 stiffness and mass matrices. These diagnostics do not adjust any native frequency, mode shape or comparison value.

**M1_L3_FISHBELLY_35_4M**

- HREC, rated at `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_a7ea6204f390`
- HREC, cubic at `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_2abcd6d12e4d`
- RHS integrals at `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_84590c93baa9`

**C02_DEEP_TWIN_OBS_38M**

- HREC, rated at `E:\ANSYS_APDL_Workspace\runs\r2_flagships\C02_DEEP_TWIN_OBS_38M_ef1f695f7e18`
- RHS integrals at `E:\ANSYS_APDL_Workspace\runs\r2_flagships\C02_DEEP_TWIN_OBS_38M_ed454e70f730`

## SolidWorks 2018 SP0 readback

The pure assembly contains only vehicle inventory. The bridge scene has two children. The BOM-excluded reference module is fixed and the exact pure assembly is mated to it. All direct components are checked for their fixed flag, fully constrained status, path and pose. For a nested occurrence, v26 reports the fixed status of the root branch when queried from the root. The audit records that inherited flag and checks the individual fixed flag again in the direct owning document. Each document has one fixed datum. Each document is closed, reopened from disk, then subjected to `ForceRebuild3(False)` and a feature-tree check. The mate record matches native feature types and endpoints to successful AddMate5 calls. In the tables below, an OpenDoc6 mask of 32 means [swFileLoadWarning_NeedsRegen](https://help.solidworks.com/2018/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swFileLoadWarning_e.html?id=2.10.1.323). This file-load request remains visible separately from the post-rebuild feature errors and warnings. The final regeneration status is checked with `IModelDocExtension.NeedsRebuild2` on each production assembly.

The smoke fixture reproduced load mask 32 in six isolated trials, including a normal save and a save with the rebuild mark. In each trial the rebuild request changed from 1 to 0 after regeneration. Save masks and feature warnings were checked separately.

The detector traverses leaf bodies with `TreatSubAssembliesAsComponents = False` and coincidences excluded. It includes hidden bodies. Every pair is classified and retained. The R1 end-gap audit uses native poses, measured cut planes and the nominal section profiles. The interference detector measures positive intersection volume separately.

The SMOKE_3 control read 0.000000000 mm³. The deliberate 80 × 50 × 2 mm overlap read 8000.000000000 mm³. A third witness has independent end slopes (0.25, −0.38) and (−0.42, 0.18). Its hollow stock read 390000.000000 mm³ against 390,000 mm³.

| Measure | M1 | C02 |
|---|---:|---:|
| Vehicle leaves | 2824 | 2558 |
| Reference leaves | 15 | 29 |
| Unique vehicle SLDPRTs | 339 | 352 |
| Pure subassemblies, all depths | 19 | 20 |
| Pure tree AddMate5 features | 3161 | 2935 |
| Additional reference mates | 14 | 28 |
| Additional scene mates | 3 | 3 |
| Complete scene tree mates | 3178 | 2966 |
| Rebuild errors | 0 | 0 |
| Rebuild warnings | 0 | 0 |
| Pure self-interference mm³ | 0.000000 | 0.000000 |
| Vehicle against bridge / rails mm³ | 0.000000 | 0.000000 |
| Largest posed R1 end gap mm | 1.391526894e-09 | 2.360138751e-09 |
| Largest origin drift mm | 1.8343895e-12 | 9.0194945e-13 |
| Largest world bound drift mm | 5.0201697e-07 | 5.021227e-07 |
| Largest template volume relative error | 4.6657016e-09 | 4.6657016e-09 |
| Largest native cap residual mm | 9.7344355e-13 | 5.0337512e-13 |
| SolidWorks mass kg | 17769.683609168 | 14094.735858226 |
| R1 net kg | 17769.683609198 | 14094.735858236 |

### M1_L3_FISHBELLY_35_4M

- Pure vehicle `E:\SolidWorks_CAD_Workspace\models\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\M1_L3_FISHBELLY_35_4M.SLDASM`
- Bridge scene `E:\SolidWorks_CAD_Workspace\models\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\M1_L3_FISHBELLY_35_4M_BridgeScene.SLDASM`
- Vehicle STEP `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\M1_L3_FISHBELLY_35_4M.STEP`
- [All parts, poses and native feature receipts](M1_L3_FISHBELLY_35_4M_sw_readback.json)
- [Each R1 cut, owner, occurrence path and STEP comparison](M1_L3_FISHBELLY_35_4M_occurrences.csv)
- [Mate tree and R1 contact groups](M1_L3_FISHBELLY_35_4M_mates_gaps.json)

The 10 root modules contain 2824 R1 parts once each. The vehicle mate inventory is Coincident 54, Concentric 302, Distance 302, Lock 2503. All 16 wheels match the native running strips within 0 mm vertically and 0 mm transversely. The 3,700 mm reference section uses 0.65 component transparency. All 6 sole plates lie fully under the flat segment of the R1 soffit. The smallest transverse and longitudinal edge margins are 2225.000 and 235.000 mm. The largest vertical gap at a sole, above or below, is 3.55271e-15 mm.

R1 transport envelopes from left to right measure 10,500.000, 8,975.610, 9,224.390, 10,500.000 mm. The horizontal subassemblies alone span 1,720.005, 8,975.610, 9,224.390, 1,720.005 mm in X across their direct members. The maximum stock member length is 9224.390 mm. The cut list contains 112 coaxial fastener stacks. The transport check covers inventory and extents. A removal sequence has not been simulated.

The R1 loaded-clearance calculation covers 217 states including the unloaded geometry. Its lower bounds are 56.00373 mm at the truck and 258.96638 mm for the structure. These come from the M2 displacements. Native CAD interference uses the unloaded pose.

The largest SolidWorks versus OCCT volume difference across all 2839 occurrences was 6.16958484e-10 relative. The largest world extent difference was 6.45871978e-09 mm. The sum of individual native vehicle masses is 17769.683609168 kg. The STEP inventory sums to 17769.683609199 kg.

A second cold load measured all 788 R1 end planes, including square ends. 196 of 394 members have nonparallel end faces. The largest normal offset at an inner or outer profile vertex was 1.220087142e-09 mm. The number with two nonzero local slope components was 0. The compound-cut witness exercises both local slope components on each end.

Nominal R1 end gap 6.783724153e-12 mm over 5211 groups. Minimum post spacing 420.000 mm. The audit returned zero clashes, illegal CERIG links and hollow-to-solid substitutions. The reimported OCCT vehicle is a single connected component with zero internal and bridge volume.

The independent DFM routine proposes transport splits at X = -11,810.000, -2,289.593, 9,860.000 mm from the moment envelope. Only the R1 physical flange stations below define the actual assembly breaks. At each station the two adjacent modules each own four flanges and eight ribs. A separate child owns the sixteen M20 stacks. The audit transforms the two sets of 22 mm bore centres into the native rail frame and compares each to the 20 mm shank axis. Seating uses the X extents of the flange, ribs, head and nut. The two error columns take the larger measurement from the pure and bridge documents.

| Joint | X mm | Left owner | Right owner | M20 stacks | Seat Δ mm | Axis Δ mm |
|---|---:|---|---|---:|---:|---:|
| SubAsm_07_Splice_Bolts_J01 | -17550.000000 | SubAsm_04_EndTower_Left | SubAsm_02_Ramp_Left | 16 | 3.33603e-09 | 0 |
| SubAsm_07_Splice_Bolts_J02 | -10260.000000 | SubAsm_02_Ramp_Left | SubAsm_01_MainSpan_Seg1 | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J03 | -8550.000000 | SubAsm_01_MainSpan_Seg1 | SubAsm_01_MainSpan_Seg2 | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J04 | 425.609756 | SubAsm_01_MainSpan_Seg2 | SubAsm_01_MainSpan_Seg3 | 16 | 3.33335e-09 | 0 |
| SubAsm_07_Splice_Bolts_J05 | 9650.000000 | SubAsm_01_MainSpan_Seg3 | SubAsm_01_MainSpan_Seg4 | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J06 | 11360.000000 | SubAsm_01_MainSpan_Seg4 | SubAsm_03_Ramp_Right | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J07 | 18650.000000 | SubAsm_03_Ramp_Right | SubAsm_05_EndTower_Right | 16 | 3.33239e-09 | 0 |

| Saved assembly | Children | Direct parts | Fixed | Fully constrained | Mates | Errors / warnings | Open / save masks |
|---|---|---:|---:|---:|---:|---:|---:|
| SubAsm_Ladder_Hatch_L | — | 66 | 1 | 66 | 68 | 0 / 0 | 32 / 0 |
| SubAsm_Ladder_Hatch_R | — | 74 | 1 | 74 | 76 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J01 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J02 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J03 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J04 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J05 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J06 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J07 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg1 | SubAsm_07_Splice_Bolts_J02 | 110 | 1 | 111 | 112 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg2 | SubAsm_07_Splice_Bolts_J03 | 306 | 1 | 307 | 308 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg3 | SubAsm_07_Splice_Bolts_J04, SubAsm_07_Splice_Bolts_J05 | 307 | 1 | 309 | 312 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg4 | SubAsm_07_Splice_Bolts_J06 | 110 | 1 | 111 | 112 | 0 / 0 | 32 / 0 |
| SubAsm_02_Ramp_Left | SubAsm_07_Splice_Bolts_J01 | 420 | 1 | 421 | 422 | 0 / 0 | 32 / 0 |
| SubAsm_03_Ramp_Right | SubAsm_07_Splice_Bolts_J07 | 420 | 1 | 421 | 422 | 0 / 0 | 32 / 0 |
| SubAsm_04_EndTower_Left | SubAsm_Ladder_Hatch_L | 249 | 1 | 250 | 251 | 0 / 0 | 32 / 0 |
| SubAsm_05_EndTower_Right | SubAsm_Ladder_Hatch_R | 256 | 1 | 257 | 258 | 0 / 0 | 32 / 0 |
| SubAsm_06_Portal_Rail1 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| SubAsm_07_Portal_Rail2 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| M1_L3_FISHBELLY_35_4M | SubAsm_01_MainSpan_Seg1, SubAsm_01_MainSpan_Seg2, SubAsm_01_MainSpan_Seg3, SubAsm_01_MainSpan_Seg4, SubAsm_02_Ramp_Left, SubAsm_03_Ramp_Right, SubAsm_04_EndTower_Left, SubAsm_05_EndTower_Right, SubAsm_06_Portal_Rail1, SubAsm_07_Portal_Rail2 | 0 | 1 | 10 | 27 | 0 / 0 | 0 / 0 |
| SubAsm_Ref_Bridge_And_Rails | — | 15 | 1 | 15 | 14 | 0 / 0 | 32 / 0 |
| M1_L3_FISHBELLY_35_4M_BridgeScene | SubAsm_Ref_Bridge_And_Rails, M1_L3_FISHBELLY_35_4M | 0 | 1 | 2 | 3 | 0 / 0 | 0 / 0 |

#### Native view exports

| PNG copy | Pixels | Original export |
|---|---:|---|
| [01_pure_iso](screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_01_pure_iso.png` |
| [02_pure_front](screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_02_pure_front.png` |
| [03_bridge_iso](screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_03_bridge_iso.png` |
| [04_bridge_front](screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_04_bridge_front.png` |
| [05_closeup_chord_elbow_flange](screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png` |
| [06_closeup_ramp_tower_doorway](screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png` |
| [07_closeup_web_miter_node](screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png` |
| [08_closeup_bottom_bracing_seat](screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png` |
| [09_closeup_portal_bogie](screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png` |
| [10_closeup_tower_ladder_hatch](screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png) | 2304 × 3200 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\M1_L3_FISHBELLY_35_4M_4eaab8181e78\screenshots\M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png` |

### C02_DEEP_TWIN_OBS_38M

- Pure vehicle `E:\SolidWorks_CAD_Workspace\models\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\C02_DEEP_TWIN_OBS_38M.SLDASM`
- Bridge scene `E:\SolidWorks_CAD_Workspace\models\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\C02_DEEP_TWIN_OBS_38M_BridgeScene.SLDASM`
- Vehicle STEP `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\C02_DEEP_TWIN_OBS_38M.STEP`
- [All parts, poses and native feature receipts](C02_DEEP_TWIN_OBS_38M_sw_readback.json)
- [Each R1 cut, owner, occurrence path and STEP comparison](C02_DEEP_TWIN_OBS_38M_occurrences.csv)
- [Mate tree and R1 contact groups](C02_DEEP_TWIN_OBS_38M_mates_gaps.json)

The 10 root modules contain 2558 R1 parts once each. The vehicle mate inventory is Coincident 54, Concentric 342, Distance 342, Lock 2197. All 32 wheels match the native running strips within 0 mm vertically and 0 mm transversely. The 3,700 mm reference section uses 0.65 component transparency. All 12 sole plates lie fully under the flat segment of the R1 soffit. The smallest transverse and longitudinal edge margins are 285.000 and 235.000 mm. The largest vertical gap at a sole, above or below, is 3.55271e-15 mm.

R1 transport envelopes from left to right measure 11,470.280, 11,234.266, 11,545.455 mm. The horizontal subassemblies alone span 3,572.969, 11,234.266, 3,257.540 mm in X across their direct members. The maximum stock member length is 11234.266 mm. The cut list contains 96 coaxial fastener stacks. The transport check covers inventory and extents. A removal sequence has not been simulated.

The R1 loaded-clearance calculation covers 217 states including the unloaded geometry. Its lower bounds are 57.00000 mm at the truck and 246.77566 mm for the structure. These come from the M2 displacements. Native CAD interference uses the unloaded pose.

The largest SolidWorks versus OCCT volume difference across all 2587 occurrences was 6.11942941e-10 relative. The largest world extent difference was 6.45871978e-09 mm. The sum of individual native vehicle masses is 14094.735858226 kg. The STEP inventory sums to 14094.735858137 kg.

A second cold load measured all 784 R1 end planes, including square ends. 230 of 392 members have nonparallel end faces. The largest normal offset at an inner or outer profile vertex was 2.273736754e-09 mm. The number with two nonzero local slope components was 0. The compound-cut witness exercises both local slope components on each end.

Nominal R1 end gap 2.398206572e-12 mm over 4645 groups. Minimum post spacing 390.000 mm. The audit returned zero clashes, illegal CERIG links and hollow-to-solid substitutions. The reimported OCCT vehicle is a single connected component with zero internal and bridge volume.

The independent DFM routine proposes transport splits at X = -3,945.000, 7,675.000 mm from the moment envelope. Only the R1 physical flange stations below define the actual assembly breaks. At each station the two adjacent modules each own four flanges and eight ribs. A separate child owns the sixteen M20 stacks. The audit transforms the two sets of 22 mm bore centres into the native rail frame and compares each to the 20 mm shank axis. Seating uses the X extents of the flange, ribs, head and nut. The two error columns take the larger measurement from the pure and bridge documents.

| Joint | X mm | Left owner | Right owner | M20 stacks | Seat Δ mm | Axis Δ mm |
|---|---:|---|---|---:|---:|---:|
| SubAsm_07_Splice_Bolts_J01 | -15525.000000 | SubAsm_04_EndTower_Left | SubAsm_02_Ramp_Left | 16 | 3.33421e-09 | 2.27374e-13 |
| SubAsm_07_Splice_Bolts_J02 | -9115.000000 | SubAsm_02_Ramp_Left | SubAsm_01_MainSpan_Seg1 | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J03 | -5554.720280 | SubAsm_01_MainSpan_Seg1 | SubAsm_01_MainSpan_Seg2 | 16 | 3.3333e-09 | 0 |
| SubAsm_07_Splice_Bolts_J04 | 5679.545455 | SubAsm_01_MainSpan_Seg2 | SubAsm_01_MainSpan_Seg3 | 16 | 3.33421e-09 | 0 |
| SubAsm_07_Splice_Bolts_J05 | 8925.000000 | SubAsm_01_MainSpan_Seg3 | SubAsm_03_Ramp_Right | 16 | 3.33603e-09 | 0 |
| SubAsm_07_Splice_Bolts_J06 | 15725.000000 | SubAsm_03_Ramp_Right | SubAsm_05_EndTower_Right | 16 | 3.33603e-09 | 2.27374e-13 |

The full scene detector also returned **6 reference-only intersections**, totalling 5879299999.999992 mm³. These remain in the scene and the pair ledger. The locked R1 contour inventory is preserved. The total includes overlapping reference solids and must not be treated as vehicle interference or as a zero-intersection scene.

An independent check clips each R1 section polygon to the corresponding rectangular obstacle and multiplies the intersecting area by 3,700 mm. The volumes below apply to each pair. Summing them counts shared regions more than once.

| R1 reference pair | Section calculation mm³ | Reference assembly mm³ | Scene mm³ | Agreement |
|---|---:|---:|---:|---|
| P02583 / P02584 | 1295000000.0000 | 1295000000.0000 | 1295000000.0000 | Yes |
| P02583 / P02585 | 1295000000.0000 | 1295000000.0000 | 1295000000.0000 | Yes |
| P02583 / P02586 | 1295000000.0000 | 1295000000.0000 | 1295000000.0000 | Yes |
| P02583 / P02587 | 1295000000.0000 | 1295000000.0000 | 1295000000.0000 | Yes |
| P02584 / P02586 | 349650000.0000 | 349650000.0000 | 349650000.0000 | Yes |
| P02585 / P02587 | 349650000.0000 | 349650000.0000 | 349650000.0000 | Yes |

| Saved assembly | Children | Direct parts | Fixed | Fully constrained | Mates | Errors / warnings | Open / save masks |
|---|---|---:|---:|---:|---:|---:|---:|
| SubAsm_Ladder_Hatch_L | — | 58 | 1 | 58 | 60 | 0 / 0 | 32 / 0 |
| SubAsm_Ladder_Hatch_R | — | 58 | 1 | 58 | 60 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J01 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J02 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J03 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J04 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J05 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_07_Splice_Bolts_J06 | — | 48 | 1 | 48 | 79 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg1 | SubAsm_07_Splice_Bolts_J02 | 138 | 1 | 139 | 140 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg2 | SubAsm_07_Splice_Bolts_J03, SubAsm_07_Splice_Bolts_J04 | 322 | 1 | 324 | 327 | 0 / 0 | 32 / 0 |
| SubAsm_01_MainSpan_Seg3 | SubAsm_07_Splice_Bolts_J05 | 138 | 1 | 139 | 140 | 0 / 0 | 32 / 0 |
| SubAsm_02_Ramp_Left | SubAsm_07_Splice_Bolts_J01 | 348 | 1 | 349 | 350 | 0 / 0 | 32 / 0 |
| SubAsm_03_Ramp_Right | SubAsm_07_Splice_Bolts_J06 | 384 | 1 | 385 | 386 | 0 / 0 | 32 / 0 |
| SubAsm_04_EndTower_Left | SubAsm_Ladder_Hatch_L | 242 | 1 | 243 | 244 | 0 / 0 | 32 / 0 |
| SubAsm_05_EndTower_Right | SubAsm_Ladder_Hatch_R | 242 | 1 | 243 | 244 | 0 / 0 | 32 / 0 |
| SubAsm_06_Portal_Rail1 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| SubAsm_07_Portal_Rail2 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| SubAsm_08_Portal_Rail3 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| SubAsm_09_Portal_Rail4 | — | 85 | 1 | 85 | 120 | 0 / 0 | 32 / 0 |
| SubAsm_06_InnerPortals | SubAsm_07_Portal_Rail2, SubAsm_08_Portal_Rail3 | 0 | 1 | 2 | 3 | 0 / 0 | 32 / 0 |
| C02_DEEP_TWIN_OBS_38M | SubAsm_01_MainSpan_Seg1, SubAsm_01_MainSpan_Seg2, SubAsm_01_MainSpan_Seg3, SubAsm_02_Ramp_Left, SubAsm_03_Ramp_Right, SubAsm_04_EndTower_Left, SubAsm_05_EndTower_Right, SubAsm_06_Portal_Rail1, SubAsm_06_InnerPortals, SubAsm_09_Portal_Rail4 | 0 | 1 | 10 | 27 | 0 / 0 | 0 / 0 |
| SubAsm_Ref_Bridge_And_Rails | — | 29 | 1 | 29 | 28 | 0 / 0 | 32 / 0 |
| C02_DEEP_TWIN_OBS_38M_BridgeScene | SubAsm_Ref_Bridge_And_Rails, C02_DEEP_TWIN_OBS_38M | 0 | 1 | 2 | 3 | 0 / 0 | 0 / 0 |

#### Native view exports

| PNG copy | Pixels | Original export |
|---|---:|---|
| [01_pure_iso](screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_01_pure_iso.png` |
| [02_pure_front](screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_02_pure_front.png` |
| [03_bridge_iso](screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png` |
| [04_bridge_front](screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png) | 3840 × 2304 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_04_bridge_front.png` |
| [05_closeup_chord_elbow_flange](screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png` |
| [06_closeup_ramp_tower_doorway](screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png` |
| [07_closeup_web_miter_node](screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png` |
| [08_closeup_bottom_bracing_seat](screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png` |
| [09_closeup_portal_bogie](screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png) | 2880 × 1728 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png` |
| [10_closeup_tower_ladder_hatch](screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png) | 2304 × 3200 | `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\C02_DEEP_TWIN_OBS_38M_6b3deb9efae3\screenshots\C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png` |

## Inspection items

The DFM angle screen remains open. The R1 geometry models end flanges and fasteners, and an acute bar-axis angle can occur at a bolted transition. The angle screen alone does not qualify weld access, fabrication sequence or the connection. The [joint map](dfm_joint_map.csv) lists every flagged pair, unrounded angles, coordinates and both part paths in the reopened pure assembly. Coordinates are in the R1 rail frame. Beam indices start at zero and node numbers start at one. Each angle was recomputed from the member ends in the native graph. Adjacent mesh elements can flag the same two parts.

| Vehicle | Flagged FE pairs | Distinct part pairs | Flags at transport stations |
|---|---:|---:|---:|
| M1_L3_FISHBELLY_35_4M | 12 | 12 | 12 |
| C02_DEEP_TWIN_OBS_38M | 40 | 20 | 0 |

For M1, inspect the bolted chord changes at X = −10,260, −8,550, 9,650 and 11,360 mm. For C02, the smallest angles occur at the two X-brace crossings at (−8,710, −2,020, ±650) mm. View 07 shows the positive-Z crossing. The other C02 flags occur between diagonals and chords.

| Vehicle | Joint | Access angle (degrees, grouped) | Occurrences |
|---|---|---:|---:|
| M1_L3_FISHBELLY_35_4M | mid chord / root chord | 11.5674399 | 4 |
| M1_L3_FISHBELLY_35_4M | mid chord / outer chord | 18.7563880 | 4 |
| M1_L3_FISHBELLY_35_4M | mid chord / outer chord | 28.0847235 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / gravity diagonal | 13.7072703 | 8 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 24.7795494 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 25.8640817 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 26.8696228 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 27.8039427 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 27.9863178 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 28.3878549 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 29.0708500 | 4 |
| C02_DEEP_TWIN_OBS_38M | gravity diagonal / outer chord | 29.2941343 | 4 |

The maximum wall thickness ratio equals the 2.5 limit on both vehicles. All 128 M1 steel-to-aluminium interface checks met the R1 insulation callout, bolt pitch and end plate clearance conditions. This is a design check. Actual isolation and installation require inspection.

The scene geometry is for inspection. Rigid mates and a wheel contact check do not establish articulation, installed wheel load sharing or operational safety. Review joint access, the independent HREC broadband difference, reference contour ownership and the native assembly trees before any follow-on work.

## Verification

The [pytest run](pytest.xml) passed 149 with zero skipped and zero failures. `test_m1_physics` 35, `test_m4_cad_sw` 44, `test_r1_ssot_geom_fea` 40, `test_r2_flagships` 30.

The additional [offline storage checks](storage_checks.json) recorded 26/26 for `archive_checks` and 9/10 for `storage_entry_checks`.

The repository inventory check flagged `LlmWpfPrototype/.build_out/publish/LlmWpfPrototype/win-x64/Research/Paired/Solver/recheck.py` and `ThesisExperiments/Ch5_CrossSectionDesign/run_step1_pigp_v4.py`. These files predate the work and remain outside the R2 write scope.

The published recheck copy has the same SHA-256 as its source.

The offline replay entry is `IntelligentDesignEngine/deep_span/m4_cad_sw/run_m4_cad_sw_verify.py --offline`. It reads saved evidence and checks file hashes, signed states, R1, assembly constraints, interference classifications, wheel contacts and lossless PNG copies without launching native software.

Engineering release remains false. R3 awaits inspection. No WPF, Wave 1 or Step 2.1 reruns were performed.

### Storage and processes

All accepted cases exited with zero errors and zero warnings. Each archived binary was hash-checked and read back at its original path. The WLB queue is empty. The private CAD sessions have exited. No active native solver or CAD application remains.

The [serial evidence ledger](serial_history.json) records 20 large solver files (5,913,772,032 bytes), including retained diagnostics. The last ANSYS archive receipt was written at 2026-12-29T04:47:08.126+00:00. The first CAD worker checked the empty queue at 2026-12-29T04:47:45.936+00:00. The ledger checks the order of OCCT and solver artifact timestamps together with the CAD start gates and private process exits. It includes 4 interrupted or rejected CAD attempts, separate from the completed sessions. Solver file timestamps bound the evidence intervals and are not exact process launch times.

The ledger also identifies 2 completed export session(s) whose results were superseded. The first M1 framing trial used unprojected coordinates and view 09 was blank. The first C02 tower view left two pixels above the guardrail. The delivered views were recaptured in camera coordinates with more headroom for the compact tower. Each PNG was checked pixel by pixel against its native viewport capture.

During the C02 build, additional SolidWorks processes were observed (PIDs 40664, 9384). The R2 worker did not launch or close them. The longer-lived session displayed the M1 assembly. The worker continued only with C02. The serial ledger includes a separate Windows exit observation for the private C02 process. No solver or OCCT run was started during CAD work.

The Windows process snapshot retains terminated objects. Each has a signaled wait handle and zero threads. Their PIDs are 20820.

## Native inspection views

Select a view to open the full-resolution PNG. The originals and pixel dimensions are listed with the corresponding assembly above.

| Detail | M1 | C02 |
|---|---|---|
| 01 · Pure assembly, isometric | [![M1 Pure assembly, isometric](screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png)](screenshots/M1_L3_FISHBELLY_35_4M_01_pure_iso.png) | [![C02 Pure assembly, isometric](screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png)](screenshots/C02_DEEP_TWIN_OBS_38M_01_pure_iso.png) |
| 02 · Pure assembly, front elevation | [![M1 Pure assembly, front elevation](screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png)](screenshots/M1_L3_FISHBELLY_35_4M_02_pure_front.png) | [![C02 Pure assembly, front elevation](screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png)](screenshots/C02_DEEP_TWIN_OBS_38M_02_pure_front.png) |
| 03 · Bridge and rails, isometric | [![M1 Bridge and rails, isometric](screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png)](screenshots/M1_L3_FISHBELLY_35_4M_03_bridge_iso.png) | [![C02 Bridge and rails, isometric](screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png)](screenshots/C02_DEEP_TWIN_OBS_38M_03_bridge_iso.png) |
| 04 · Bridge and rails, front elevation | [![M1 Bridge and rails, front elevation](screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png)](screenshots/M1_L3_FISHBELLY_35_4M_04_bridge_front.png) | [![C02 Bridge and rails, front elevation](screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png)](screenshots/C02_DEEP_TWIN_OBS_38M_04_bridge_front.png) |
| 05 · Elbow flanges, ribs and fasteners | [![M1 Elbow flanges, ribs and fasteners](screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png)](screenshots/M1_L3_FISHBELLY_35_4M_05_closeup_chord_elbow_flange.png) | [![C02 Elbow flanges, ribs and fasteners](screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png)](screenshots/C02_DEEP_TWIN_OBS_38M_05_closeup_chord_elbow_flange.png) |
| 06 · Ramp and tower doorway | [![M1 Ramp and tower doorway](screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png)](screenshots/M1_L3_FISHBELLY_35_4M_06_closeup_ramp_tower_doorway.png) | [![C02 Ramp and tower doorway](screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png)](screenshots/C02_DEEP_TWIN_OBS_38M_06_closeup_ramp_tower_doorway.png) |
| 07 · Web cuts and crossing plate | [![M1 Web cuts and crossing plate](screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png)](screenshots/M1_L3_FISHBELLY_35_4M_07_closeup_web_miter_node.png) | [![C02 Web cuts and crossing plate](screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png)](screenshots/C02_DEEP_TWIN_OBS_38M_07_closeup_web_miter_node.png) |
| 08 · Lower ties and bottom bracing | [![M1 Lower ties and bottom bracing](screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png)](screenshots/M1_L3_FISHBELLY_35_4M_08_closeup_bottom_bracing_seat.png) | [![C02 Lower ties and bottom bracing](screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png)](screenshots/C02_DEEP_TWIN_OBS_38M_08_closeup_bottom_bracing_seat.png) |
| 09 · Portal, wheel and axle | [![M1 Portal, wheel and axle](screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png)](screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png) | [![C02 Portal, wheel and axle](screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png)](screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png) |
| 10 · Tower landing, ladder and gate | [![M1 Tower landing, ladder and gate](screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png)](screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png) | [![C02 Tower landing, ladder and gate](screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png)](screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png) |
