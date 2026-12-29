# R2-R2 · Bridge inspection vehicles

**Both vehicles pass the geometry, structural comparison and assembly checks. Engineering release remains false.** The 30° weld-access screen still flags both designs. Review the flagged pairs against their actual bolted or welded connections.

[Inspect 20 native views](R2_inspection.html) · [Evidence and hashes](r2_flagships_evidence.json) · [Test results](pytest.xml) · [Serial run history](serial_history.json)

The response limit is 6.0 in the 1.35–3.30 Hz band at 2% damping. The native peak below is the highest of three separate 36-mode studies.

| Vehicle | R1 mass (kg) | M2 peak | Highest native peak | Margin to 6.0 | Minimum native λcr | Wheels seated | Largest R1 gap after reopen (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|
| M1 | 18,011.7813 | 5.8475 | 5.9071 | 0.0929 | 10.6169 | 16/16 | 1.392e-09 |
| C02 | 14,128.9197 | 5.2408 | 5.3271 | 0.6729 | 20.3829 | 32/32 | 2.36e-09 |

## Geometry and fabrication

The fabrication rows supply the cut list, the analysis axes, the STEP solids and the native part templates. The placement and contact audit uses the returned native transforms and measured end planes. A joint with a missing seat fails even when its interference volume is zero.

| Check | M1 · 35.4 m | C02 · 38 m |
|---|---:|---:|
| Net vehicle occurrences | 2696 | 2430 |
| Waist-rail contacts on posts | 128 | 112 |
| Remaining waist brackets | 0 | 0 |
| Landing returns | 4 | 4 |
| Direct width between waist rails (mm) | 1160.0 | 1160.0 |
| A-frames / X stays / Z stays | 4 / 8 / 4 | 8 / 16 / 8 |
| Rib seats / diaphragm edges | 192 / 64 | 160 / 64 |
| Flange plates / M20 stacks | 56 / 112 | 48 / 96 |
| Shortest post pitch (mm) | 420.0 | 420.0 |
| Longest transport module (mm) | 10500.00 | 11545.45 |
| R1 end checks | 5151 | 4569 |
| Connected components in STEP | 1 | 1 |
| OCCT internal / vehicle–bridge / reference–reference (mm³) | 0.0 / 0.0 / 0.0 | 0.0 / 0.0 / 0.0 |
| Loaded clearance lower bounds, truck / structure (mm) | 56.14 / 259.11 | 57.00 / 246.78 |
| Min. angle / pairs below 30° | 11.57° / 12 | 24.78° / 32 |

### Rails, landings and flange seats

The 30 × 30 × 3 mm rails are centred at Z = ±595 mm. Their outer faces bear on the posts at ±610 mm. The change from ±540 mm increases the distance between the two inside faces from 1,050 to 1,160 mm. Other features can still govern the swept walking envelope. The ramps meet the towers directly. Each 4 mm landing toe plate fills |Z| = 606–610 mm, with an end return to the ramp skirt. The door rails share the ramp miter plane.

Each PL10 triangular rib follows a chord skin for 75 mm and bears on the flange back. The 10 mm thickness is centred across the chord. The gap from this strip to a 50 mm diameter wrench envelope around each M20 centre is 50 mm. The tower faces use two internal PL10 diaphragms per plate at the bolt levels. The four post walls support each diaphragm. Tool access for a particular socket, weld preparation and diaphragm installation sequence still require shop review.

### Bridge and access options

C02 keeps the two supplied rectangular inserts in the rail coordinate system. Each replaces a 1,000 × 350 mm pocket in the concrete section. The union is unchanged. The original vertices remain in the bridge input. Including both coordinate systems and leaving the concrete uncut previously produced six positive-volume pairs. The section clipping check, STEP reimport and both native reference checks now agree on zero.

At C02’s left elbow, the rail post at −8,515 mm now serves as the end frame. The next post is at −7,139.86 mm, giving the first full horizontal X bay 1,375.14 mm. C02’s minimum angle rises from 13.71° in the preceding revision to 24.78°. M1’s minimum is 11.57°. The [joint ledger](dfm_joint_map.csv) maps each flagged beam pair to its actual part, owner and occurrence. A beam-axis angle does not establish a weld preparation angle.

Both delivered assemblies use 1,500 mm towers with the flap disabled. The separate 950 mm M1 variant includes two inward flaps, two pins, fourteen knuckles and four chains of 21 links each. Its deployed STEP has one component of 2,774 vehicle solids, zero internal and bridge overlap and 57.0 mm minimum measured clearance including the bogie. The deployed check leaves hinge travel, chain tension, handover to the bridge and personnel loading unqualified. [Supplemental STEP cases](additional_occt.json) also include the raw C02, F06 and legacy P5.

## Bracing and response

Each leg has equal X reaches on either side of the rail, with matching frames front and rear. The spatial option adds header braces along Z. The lower-plane section can be set independently by zone. The following comparisons retain the same damping, frequency band and excitation. Only the selected rows were carried through all three native studies.

| Vehicle | Configuration | Stay RHS (mm) | Lower sway RHS (mm) | Mass (kg) | f₂ (Hz) | Z peak | Y peak |
|---|---|---|---|---:|---:|---:|---:|
| M1 | X pairs only | 100 × 70 × 8 | Base | 17,880.018 | 1.33428 | 5.35638 | 0.34220 |
| M1 | Spatial 79 x 59 x 5 | 79 × 59 × 5 | Base | 17,853.488 | 1.33299 | 5.01293 | 0.34144 |
| M1 | Spatial, standard lower braces | 100 × 70 × 8 | Base | 17,915.744 | 1.35528 | 5.86224 | 0.32677 |
| M1 | Selected | 100 × 70 × 8 | 70 × 60 × 6 | 18,011.781 | 1.35531 | 5.84747 | 0.32573 |
| C02 | X pairs only | 79 × 59 × 5 | Base | 13,994.807 | 1.94129 | 5.59658 | 0.32602 |
| C02 | Spatial, standard lower braces | 79 × 59 × 5 | Base | 14,031.924 | 1.94433 | 5.29755 | 0.32069 |
| C02 | Selected | 79 × 59 × 5 | 70 × 60 × 6 | 14,128.920 | 1.94555 | 5.24081 | 0.31969 |

With the selected portal sections held fixed, the lower-brace change shifts the Z peak by -0.25% on M1 and -1.07% on C02. M1’s second mode is close to the low end of the band. Moving a mode into the band can increase response even when stiffness increases. The selected M1 stay avoids relying on a peak just outside the scan. [Reproducible bracing comparisons](bracing_comparison.json)

The raw C02 has a peak of 13.6745, minimum rail reaction -19.025 kN and minimum seat reaction -9.515 kN. The tuned graph retains the same bridge profile and four rail positions. The recorded base recipe is followed by the spatial bracing operator. The earlier C02 search CSV and rejected cubic run are retained as historical files only.

## ANSYS 18.0 and M2

Three native runs per vehicle share the signed 216-state inventory. Rated HREC includes rated prestress in the modal analysis. Linear HREC uses the same unprestressed modal basis as M2. Integrated RHS uses section integrals of the same hollow tubes. All three use quadratic BEAM188. The integrated stress check recovers axial force and both bending moments at each element end from the binary result and compares the extreme fibre stress with the solver’s linearized output.

The peak is the larger of Y and Z over 1.35–3.30 Hz. The 2% value controls the 6.0 limit. Values at 1% and 3% show sensitivity. Each buckling minimum uses all signed states, including the three settlement signs. The percentage criterion applies to the minimum. The last column separately counts individual states differing by at least 10%.

| Vehicle | Model | Errors / warnings | Mass Δ (%) | Y / Z at 2% | Peak at 1% / 3% | λcr | States ≥10% |
|---|---|---:|---:|---:|---:|---:|---:|
| M1 | Rated HREC | 0 / 0 | 7.58829e-09 | 0.3227 / 5.8419 | 11.6798 / 3.8967 | 10.7668 | 0 |
| M1 | Linear HREC | 0 / 0 | 7.58829e-09 | 0.3251 / 5.9071 | 11.8103 / 3.9402 | 10.7686 | 0 |
| M1 | Integrated RHS | 0 / 0 | 7.58829e-09 | 0.3252 / 5.8801 | 11.7565 / 3.9221 | 10.6169 | 0 |
| C02 | Rated HREC | 0 / 0 | 7.63722e-10 | 0.3187 / 5.2579 | 10.3355 / 3.5936 | 20.5083 | 0 |
| C02 | Linear HREC | 0 / 0 | 7.63722e-10 | 0.3197 / 5.3271 | 10.4583 / 3.6466 | 20.5802 | 0 |
| C02 | Integrated RHS | 0 / 0 | 7.63722e-10 | 0.3197 / 5.3250 | 10.4559 / 3.6442 | 20.3829 | 0 |

[All 78 comparisons](ansys_vs_m2.csv) · [1,296 signed buckling comparisons](signed_buckling.csv)

Relative differences use the native value as denominator. The upper bounds are exclusive. Mass must agree within 0.0001%, the first three frequencies within 2%, stress, live deflections, reactions and response within 5%, and the critical load factor within 10%. The material density factors in the beam cards conserve the mass of the actual trimmed stock. They do not modify the native CAD grade library.

### M1 · M1_L3_FISHBELLY_35_4M

| Metric | M2 | Rated HREC | Linear HREC | Integrated RHS | Max Δ (%) | Limit (%) |
|---|---:|---:|---:|---:|---:|---:|
| MTOT,X · kg | 18011.781338 | 18011.781339 | 18011.781339 | 18011.781339 | 7.5883e-09 | 0.0001 |
| f₁ · Hz | 0.577351 | 0.576293 | 0.580913 | 0.577565 | 0.61316 | 2 |
| f₂ · Hz | 1.355308 | 1.362164 | 1.365921 | 1.357676 | 0.77698 | 2 |
| f₃ · Hz | 1.861163 | 1.870288 | 1.874495 | 1.865560 | 0.71125 | 2 |
| 1.35–3.30 Hz peak · 2% damping | 5.847466 | 5.841903 | 5.907142 | 5.880100 | 1.0102 | 5 |
| Peak normal stress · MPa | 85.447240 | 84.626015 | 85.630226 | 85.447241 | 0.97042 | 5 |
| Live arm · mm | 10.938269 | 10.895984 | 10.936810 | 10.938269 | 0.38808 | 5 |
| Live bay · mm | 0.546665 | 0.534844 | 0.546931 | 0.546665 | 2.2103 | 5 |
| Live arm / limit | 0.340703 | 0.339386 | 0.340658 | 0.340703 | 0.38808 | 5 |
| Live bay / limit | 0.029954 | 0.029307 | 0.029969 | 0.029954 | 2.2103 | 5 |
| Minimum rail · kN | 61.095229 | 61.095229 | 61.095229 | 61.095229 | 1.3677e-08 | 5 |
| Minimum seat · kN | 27.126749 | 27.154304 | 27.180019 | 27.126749 | 0.19599 | 5 |
| Consistent K_G / ANTYPE,BUCKLE | 10.829557 | 10.766815 | 10.768570 | 10.616936 | 2.0027 | 10 |

M2 controls at 0.4/105LC6RW-1S-1 for λcr. The governing stress utilization is 0.3697. The deck check gives 12.708 MPa and 0.326 mm sag. The nominal, overload and parked factors are 4.313, 4.111 and 100.952.

[M2 and DFM](fish_m2.json) · [Rated HREC](fish_native.json) · [Linear HREC](fish_paired.json) · [Integrated RHS](fish_integrated.json) · [Modal projection](fish_projections.json) · [OCCT](fish_occt.json)

- Rated HREC has total arm / bay deflection 21.469 / 0.913 mm and first braking frequency 1.0500 Hz. It reaches minimum λcr at -0.4/105LC6RW-1S-1. The largest individual difference is 7.373% at 0/PATCH. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_a2a6ecb89beb`.
- Linear HREC has total arm / bay deflection 21.547 / 0.886 mm and first braking frequency 1.0534 Hz. It reaches minimum λcr at 0/105LC6RW-1S-1. The largest individual difference is 6.972% at -0.4/PATCH. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_3fc1423e67a0`.
- Integrated RHS has total arm / bay deflection 21.550 / 0.887 mm and first braking frequency 1.0460 Hz. It reaches minimum λcr at 0.4/105LC6RW-1S-1. The largest individual difference is 8.492% at 0/PATCH. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\M1_L3_FISHBELLY_35_4M_aa67b33cba5a`.

### C02 · C02_DEEP_TWIN_OBS_38M

| Metric | M2 | Rated HREC | Linear HREC | Integrated RHS | Max Δ (%) | Limit (%) |
|---|---:|---:|---:|---:|---:|---:|
| MTOT,X · kg | 14128.919724 | 14128.919724 | 14128.919724 | 14128.919724 | 7.6372e-10 | 0.0001 |
| f₁ · Hz | 0.693950 | 0.692575 | 0.697616 | 0.694294 | 0.52554 | 2 |
| f₂ · Hz | 1.945548 | 1.947944 | 1.960225 | 1.953362 | 0.74875 | 2 |
| f₃ · Hz | 2.192930 | 2.206773 | 2.205366 | 2.197592 | 0.62729 | 2 |
| 1.35–3.30 Hz peak · 2% damping | 5.240809 | 5.257924 | 5.327138 | 5.324975 | 1.6206 | 5 |
| Peak normal stress · MPa | 145.879383 | 145.496323 | 145.890991 | 145.879387 | 0.26328 | 5 |
| Live arm · mm | 8.534901 | 8.510474 | 8.534205 | 8.534901 | 0.28702 | 5 |
| Live bay · mm | 1.235384 | 1.243240 | 1.235042 | 1.235384 | 0.63196 | 5 |
| Live arm / limit | 0.401548 | 0.400399 | 0.401515 | 0.401548 | 0.28702 | 5 |
| Live bay / limit | 0.190425 | 0.191636 | 0.190373 | 0.190425 | 0.63196 | 5 |
| Minimum rail · kN | 12.261135 | 12.444434 | 12.259044 | 12.261135 | 1.4729 | 5 |
| Minimum seat · kN | 5.871611 | 5.965239 | 5.882649 | 5.871611 | 1.5695 | 5 |
| Consistent K_G / ANTYPE,BUCKLE | 21.214422 | 20.508334 | 20.580194 | 20.382940 | 4.0793 | 10 |

M2 controls at 0.4/105LC6RW-1S-1 for λcr. The governing stress utilization is 0.6312. The deck check gives 196.905 MPa and 7.341 mm sag. The nominal, overload and parked factors are 5.485, 5.229 and 141.146.

[M2 and DFM](custom_m2.json) · [Rated HREC](custom_native.json) · [Linear HREC](custom_paired.json) · [Integrated RHS](custom_integrated.json) · [Modal projection](custom_projections.json) · [OCCT](custom_occt.json)

- Rated HREC has total arm / bay deflection 19.181 / 3.665 mm and first braking frequency 1.6445 Hz. It reaches minimum λcr at 0.4/105LC6RW-1S-1. The largest individual difference is 8.375% at 0/PATCH. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\C02_DEEP_TWIN_OBS_38M_05320a177f1a`.
- Linear HREC has total arm / bay deflection 19.230 / 3.643 mm and first braking frequency 1.6513 Hz. It reaches minimum λcr at 0.4/105LC6RW-1S-1. The largest individual difference is 8.316% at -0.4/BRAKE-1D. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\C02_DEEP_TWIN_OBS_38M_0a6a709bb366`.
- Integrated RHS has total arm / bay deflection 19.232 / 3.644 mm and first braking frequency 1.6439 Hz. It reaches minimum λcr at 0.4/105LC6RW-1S-1. The largest individual difference is 8.392% at 0/PATCH. The run directory is `E:\ANSYS_APDL_Workspace\runs\r2_flagships\C02_DEEP_TWIN_OBS_38M_c293ce7b39d3`.

## SolidWorks 2018 SP0

The interference positive control measured 8,000.000 mm³ for an expected 8,000 mm³. The three-part and compound-cut controls measured 0.0 and 0.0 mm³. The first splice pilot reopened with 48 components and 79 mates.

| Check | M1 | C02 |
|---|---:|---:|
| Vehicle parts / references | 2696 / 15 | 2430 / 27 |
| Assembly documents with exactly one fixed child | 22 / 22 | 23 / 23 |
| ForceRebuild3 errors / warnings | 0 / 0 | 0 / 0 |
| File-open warning mask 32 (documents) | 20 | 21 |
| Pure / entire scene mate totals | 3033 / 3050 | 2807 / 2836 |
| Pure self-interference (mm³) | 0.0 | 0.0 |
| Vehicle–bridge interference (mm³) | 0.0 | 0.0 |
| Reference–reference interference (mm³) | 0.0 | 0.0 |
| Running wheels / maximum gap (mm) | 16 / 0.000000 | 32 / 0.000000 |
| Hanger soles on the soffit | 6 | 12 |
| Native part files / cache hits | 348 / 0 | 351 / 89 |
| Direct optical property readbacks | 2711 | 2457 |
| Reopened pure mass (kg) | 18011.781338 | 14128.919724 |
| SW vs R1 mass difference (%) | 3.9704e-10 | 3.2277e-09 |
| Reimported STEP stock mass (kg) | 18011.781338 | 14128.919724 |
| Measured cut planes / max residual (mm) | 796 / 1.22e-09 | 782 / 2.274e-09 |
| Maximum pose drift (mm) | 1.834e-12 | 9.019e-13 |
| Maximum flange or tool-seat residual (mm) | 4.617e-09 | 5.617e-09 |

Each document has one fixed child. The bridge scene fixes the reference group. The vehicle stays separate and constrained. All readbacks use the reopened assembly, including the two faces of the running interface and the split fastener ownership. OpenDoc6 warning masks are reported separately from the subsequent ForceRebuild3 result. A zero interference volume does not validate rolling contact, travel or braking behaviour.

The part cache keys cover local part geometry, material properties, native template, version and feature implementation. Copies have independent file identities. Each hit requires a hash match, cold open, rebuild, dimension and mass check. The original save receipt is retained for reused files.

### M1 files

- Pure assembly  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\M1_L3_FISHBELLY_35_4M_2a3e84654dd4\M1_L3_FISHBELLY_35_4M.SLDASM`
- Bridge scene  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\M1_L3_FISHBELLY_35_4M_2a3e84654dd4\M1_L3_FISHBELLY_35_4M_BridgeScene.SLDASM`
- Exported pure STEP  `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r2\M1_L3_FISHBELLY_35_4M_2a3e84654dd4\M1_L3_FISHBELLY_35_4M.STEP`
- Grade library  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\M1_L3_FISHBELLY_35_4M_2a3e84654dd4\structural_grades.sldmat`
- Independent OCCT STEP  `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\occt\M1_L3_FISHBELLY_35_4M_a95d9ef22a1a\M1_L3_FISHBELLY_35_4M.step`

[Cut and occurrence ledger](M1_L3_FISHBELLY_35_4M_occurrences.csv) · [Mates and gaps](M1_L3_FISHBELLY_35_4M_mates_gaps.json) · [Cold readback](M1_L3_FISHBELLY_35_4M_sw_readback.json)

### C02 files

- Pure assembly  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\C02_DEEP_TWIN_OBS_38M_5b393988c1c6\C02_DEEP_TWIN_OBS_38M.SLDASM`
- Bridge scene  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\C02_DEEP_TWIN_OBS_38M_5b393988c1c6\C02_DEEP_TWIN_OBS_38M_BridgeScene.SLDASM`
- Exported pure STEP  `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\r2r2\C02_DEEP_TWIN_OBS_38M_5b393988c1c6\C02_DEEP_TWIN_OBS_38M.STEP`
- Grade library  `E:\SolidWorks_CAD_Workspace\models\r2_flagships\r2r2\C02_DEEP_TWIN_OBS_38M_5b393988c1c6\structural_grades.sldmat`
- Independent OCCT STEP  `E:\SolidWorks_CAD_Workspace\exports\r2_flagships\occt\C02_DEEP_TWIN_OBS_38M_52da5ab9b3c9\C02_DEEP_TWIN_OBS_38M.step`

[Cut and occurrence ledger](C02_DEEP_TWIN_OBS_38M_occurrences.csv) · [Mates and gaps](C02_DEEP_TWIN_OBS_38M_mates_gaps.json) · [Cold readback](C02_DEEP_TWIN_OBS_38M_sw_readback.json)

## Native material library

The library stores SI values. The assembly uses per-occurrence appearance settings. Structural members use painted grey, the aluminium deck uses brushed silver, guards and ladders use safety yellow, running surfaces use contrasting steel blues and G10 uses amber. The concrete reference has 65% transparency. The saved grade, density and optical properties are read back independently of the shaded images.

| Grade | Density (kg/m³) | E (GPa) | ν | Tensile (MPa) | Yield or equivalent (MPa) | Shader |
|---|---:|---:|---:|---:|---:|---|
| Q355B | 7850 | 206 | 0.28 | 470 | 355 | SteelPlainCarbon |
| Q460C | 7850 | 206 | 0.28 | 550 | 460 | satinfinishstainlesssteel |
| 6082-T6 | 2700 | 70 | 0.33 | 310 | 260 | brushedaluminum |
| 6061-T6 | 2700 | 69 | 0.33 | 260 | 240 | satinfinishaluminum |
| 304_SS | 7930 | 193 | 0.3 | 515 | 205 | PolishedSteel |
| G10 | 1850 | 20 | 0.2 | 276 | 200 | GlassFibre |
| reference | 2400 | 33 | 0.2 | 2.9 | 2 | concrete |

The steel rows use nominal thin-stock strengths from [GB/T 1591, strength by thickness](https://www.narsei.com/wp-content/uploads/2022/03/GB-T-1591-2018.pdf#page=14). The [T6 profile data](https://erules.veristar.com/dy/data/bv/pdf/561-NR_2021-06.pdf#page=49) and [304 sheet values](https://info.ornl.gov/sites/publications/Files/Pub175791.pdf#page=141) are reference-grade inputs. Verify thickness, product form and weld condition before design use. The G10 card uses a nominal 40 ksi tensile value and an isotropic equivalent with the project limit in the yield field. The concrete card uses the mean and lower-fractile tensile strengths of [C30/37](https://eurocodeapplied.com/design/en1992/concrete-design-properties). Neither nonmetal has a ductile steel yield point. The concrete never enters the vehicle mass.

## Verification and limits

The four requested suites passed 170 tests with 0 skips and 0 failures. The [XML ledger](pytest.xml) records each test.

| Suite | Passed |
|---|---:|
| test_m1_physics.py | 42 |
| test_m4_cad_sw.py | 46 |
| test_r1_ssot_geom_fea.py | 49 |
| test_r2_flagships.py | 33 |

The [serial ledger](serial_history.json) includes 6 STEP checks, 6 native solver runs and 12 private CAD sessions. The last solver archive receipt was written at 2026-12-29T09:15:44.994+00:00. The first CAD worker entered its gate at 2026-12-29T09:18:50.700+00:00. Solver and STEP intervals use file timestamps. CAD intervals use the worker gate and process-stop events.

The E-drive runs submitted 20 large result files (5,622,005,760 bytes) through the archive adapter. SHA-256 and readback through the original paths were verified. WLB is connected with zero pending entries. No active CAD or solver process remained at the final check.

Windows still listed terminated process objects with signalled handles and zero threads. The PIDs were 20820.

The ledger includes 1 interrupted attempts and 1 superseded capture or export sessions. Only the final verified files are linked below.

The [storage suite record](storage_checks.json) is separate from the requested vehicle tests. It predates the current vehicle run. archive_checks 26/26, storage_entry_checks 9/10.

The repository-wide storage inventory flags test_direct_solver_inventory. The affected files are outside the vehicle modules. This result is excluded from the four-suite vehicle count.

At 1% damping at least one study exceeds 6.0. The 2% acceptance result depends on its damping assumption. Physical damping, connection flexibility and actual wheel load sharing remain unmeasured.

The evidence covers linear beam models, geometric checks and the documented configurations. Local stresses in welds, ribs and cutouts, fabrication sequence, fatigue, fail-safe access and full-scale validation remain open. Engineering release is false.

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
| 09 · Double-flanged wheels on the HN200 rail | [![M1 Double-flanged wheels on the HN200 rail](screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png)](screenshots/M1_L3_FISHBELLY_35_4M_09_closeup_portal_bogie.png) | [![C02 Double-flanged wheels on the HN200 rail](screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png)](screenshots/C02_DEEP_TWIN_OBS_38M_09_closeup_portal_bogie.png) |
| 10 · Tower landing, ladder and gate | [![M1 Tower landing, ladder and gate](screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png)](screenshots/M1_L3_FISHBELLY_35_4M_10_closeup_tower_ladder_hatch.png) | [![C02 Tower landing, ladder and gate](screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png)](screenshots/C02_DEEP_TWIN_OBS_38M_10_closeup_tower_ladder_hatch.png) |
