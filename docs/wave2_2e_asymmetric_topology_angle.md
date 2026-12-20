# Wave 2 / Batch 2E precise repair evidence

This report covers only wave 2 batch 2E. It does not promote an APDL concept candidate to native CAD verification or engineering release.

- Convention lock `0A-2E`
- Branch `feature-intelligent-design-v3`
- Baseline `0c66d00`
- `engineering_release=False` and `whole_vehicle_verified=False`

## 1. 2E geometry controls and the 60-row blind-zone reassessment

The screen used independent left and right N2 counts, a 610 mm half-bay, and sampled arm angles from 30 deg to 45 deg. It evaluated the sealed 2B input snapshot through the continuous bridge geometry kernel. Native SolidWorks and same-candidate RST evidence remain separate.

- Rows evaluated `60`
- Candidate combinations evaluated `233280`
- Search-domain unlocks `1` with IDs `G21_new`
- APDL-concept unlocks `1` with IDs `G21_new`
- CAD-verified unlocks `0` with IDs `none`
- Remaining unresolved sections `59`

| layer | unlock count | detail IDs |
|---|---:|---|
| search_domain | 1 | G21_new |
| apdl_concept_domain | 1 | G21_new |
| cad_verified_domain | 0 | none |

| unresolved primary reason | count |
|---|---:|
| MAX_REACH | 46 |
| MIN_CLEARANCE | 13 |

The only offline candidate is `G21_new`. Its search-domain representative uses N2 8/8 at 45 deg, with 184.640 mm minimum planar clearance and 3266.123 mm maximum reach. Its APDL-concept representative uses N2 7/7 with a 610 mm half-bay on both sides at 45 deg, with 184.640 mm clearance and 3266.147 mm reach. Both remain `MAPPING_REVIEW_REQUIRED` and neither is CAD-verified.

## 2. Four topology comparison

The table reports the saved 11-step RST readback. LC2 displacements use the beam tip and global vertical displacement fields. Stress is the raw LC2 EMS peak. The 3D clearance is the loaded rotated-trace minimum.

| topology | mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |
|---|---:|---:|---:|---:|---:|
| standard | 5456.583 | -15.239 | -15.611 | 120.592 | 259.952 |
| FRXFR | 5465.276 | -23.436 | -23.436 | 147.766 | 253.771 |
| K_BRACE | 5506.330 | -13.624 | -14.129 | 100.884 | 259.954 |
| X_BRACE | 5573.432 | -13.056 | -13.612 | 102.936 | 259.948 |

## 3. Repaired angle, asymmetric, half-bay, and wide-flat control cases

Positive cases are listed with the repaired P11/P18 support coupling and P16 end-tower following behavior. The wide-flat case is a deliberate collision control. It retains a healthy structural response while its 3D clearance records the collision.

| case | arm angle deg | mass kg | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | min LC2 support RFY N | LC7 max MPa | 3D clearance mm | RST |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| asymmetric_half_x | 36.000 | 5653.107 | -16.547 | -16.709 | 122.542 | 7623.106 | 157.939 | 757.034 | ARCHIVED / 11 steps / 0E-0W |
| angle_36 | 36.000 | 5262.401 | -13.718 | -13.902 | 115.116 | 5406.359 | 157.991 | 757.036 | ARCHIVED / 11 steps / 0E-0W |
| angle_42 | 42.000 | 5632.004 | -12.261 | -12.359 | 112.716 | 6943.497 | 115.193 | 757.800 | ARCHIVED / 11 steps / 0E-0W |
| wide_flat_36_control | 36.000 | 5262.401 | -13.718 | -13.902 | 115.116 | 5406.359 | 157.991 | -209.246 | ARCHIVED / 11 steps / 0E-0W |

| case | A MPa | B MPa | C MPa | limits A/B/C MPa |
|---|---:|---:|---:|---|
| asymmetric_half_x | 136.129 | 237.116 | 182.872 | 239.900 / 264.900 / 291.000 |
| angle_36 | 72.240 | 118.753 | 82.169 | 239.900 / 264.900 / 291.000 |
| angle_42 | 73.415 | 116.238 | 82.981 | 239.900 / 264.900 / 291.000 |
| wide_flat_36_control | 72.240 | 118.753 | 82.169 | 239.900 / 264.900 / 291.000 |

### Retained obsolete diagnostic records

The following directories remain on E: unchanged. They are evidence of the defect that motivated this repair and are excluded from positive-case acceptance.

| directory | status | LC2 beam UY min mm | LC2 global UY min mm | LC2 peak stress MPa | 3D clearance mm |
|---|---|---:|---:|---:|---:|
| `asym_half_x_36_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -16.767 | -114.781 | 310.746 | 230.754 |
| `angle_36_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -14.969 | -115.243 | 308.515 | -28.477 |
| `angle_42_p11beamnearest3_2e` | DEPRECATED_DIAGNOSTIC | -14.250 | -115.247 | 308.468 | -177.421 |

## 4. Native CAD boundary and archive state

Saved-copy count is `11`. Native verification remains `False`. The positive interactive mapping is `MAPPED` and the negative mapping is `MAPPING_REVIEW_REQUIRED`.

The 2E archive ledger reports `8` valid large result records and `pending=0`. The wide-flat control is retained as a collision comparison and is not a positive clearance case.

## 5. Acceptance boundary

All positive 2E cases require the LC2 beam/global displacement difference to remain below 5 mm, positive four-support RFY, stress combinations below the Q355B A/B/C limits, LC7 in the normal range, and loaded 3D clearance of at least 150 mm. `engineering_release` remains false.

```text
python -B -X utf8 ThesisExperiments\Ch5_CrossSectionDesign\wave2e_evidence.py
python -B -X utf8 ThesisExperiments\Ch5_CrossSectionDesign\wave2e_evidence.py --offline
```
