# 6.3.1  From a measured broadband failure to the locked native test

engineering_release = false

Bridge F02 used trial A_A4_F02_719. Baseline Z and Y were 9.769962 and 0.238963 at 2% damping over 1.35–3.30 Hz. The observed failure list was clash_guard, FRF_Z.

The diagnostic regime was topological_switch_required. The triage rule recommends a topology change when the uniform unstayed portal exceeds the band limit. It does not establish mathematical necessity.

## Baseline mechanisms

- Mode 2 at 1.88548 Hz was dominated by outer_chord 28.82%, root_chord 20.79%, web 19.40%.
- Mode 3 at 3.16410 Hz was dominated by root_chord 23.92%, web 22.25%, outer_chord 19.94%.
- Mode 5 at 6.00365 Hz was dominated by web 46.64%, root_chord 18.95%, outer_chord 16.63%.

The stress hotspot was P00109 under -0.4/105LC6RW+1S+1. The critical compression-work share was 11.258%. The minimum rail reaction was 27.6390 kN and the wheel maximum was 12.5414 kN.

The exact soffit gap was 259.091 mm. The four-cell contrast was largest on strength. The combined UQ corner passed = False.

## Live Chief turns

| Turn | Patient index | New analyses | Tokens | Wire SHA-256 |
|---:|---:|---:|---:|---|
| 1 | 0 | 5 | 6863 | 6080678bc9a767e5a4bbd3649eef71546b2229200070525bfbd8aaabafdceb95 |
| 2 | 8 | 5 | 9092 | 56fc0bd8021374e1ca125d5c8c68978576c526c6ad872dc8148e3fd5ff5e1372 |
| 3 | 13 | 5 | 9402 | ed18f82ad0971161f4b20fa73f958e8f7e83ed31c01b9b8e5e55bef419d4a159 |
| 4 | 13 | 4 | 11203 | 3c2dbc233c5665eea116b9ec131210b8f3131b7926ec4a2095f81ecae3678c87 |
| 5 | 13 | 1 | 11905 | 693bb6d1790d88cfbcd489a7c9b2b77724af55b621f2eda01bd269095af952d5 |

Turn 2, slot 1 proposed ballast_0, tie_60, framing_haunched_root, root_depth_delta_550, web_topology_k_brace, web_8, portal_stays_transverse_x, stay_section_40x40x4, bottom_all, bottom_zones_all, sway_12, sway_zones_all, root_140_5, mid_100_4, outer_120, seat_25, doubler_0.

Model hypothesis — Remove the measured doubler interference, deepen the root and lighten the web while softening the seat. This probes separation of lateral response below the band from vertical flexure above it, rather than indiscriminate stiffening. Sway and root-chord energy dominate the measured low modes; modal participation must confirm the intended separation.

Event E_0c77314009afb6ff17ab52220defdd9333ef5ec3ee64b8d4b86e091e39901e9b remained labelled CALIBRATING. Maximum limit-normalized σ changed from 1.79666 to 0.359091. The minimum predicted safety probability changed from 0.590128 to 0.835919. The pointwise MAE changed from 17.396 to 0.482187. These are assimilation measurements.

L2 passed with mass 9.92443 t. The immutable lock SHA-256 was 52c2e4dbf16fd96dc26f863e732a07df757d76acc447febf257fc7bf89ac228c.

## Native and stock STEP checks

| Channel | L2 | L3 |
|---|---:|---:|
| stress_mpa | 144.3412 | 144.2732 |
| live_arm_ratio | 0.6540155 | 0.6519247 |
| f1_walk_hz | 0.6390722 | 0.6412304 |
| broadband_frf_z | 3.972614 | 4.174388 |
| broadband_frf_y | 2.941927 | 2.738037 |
| lambda_cr | 4.355129 | 19.13813 |
| wheel_kn | 12.37131 | 12.37204 |

Native combined result = True. ANSYS recorded 0 warnings and 0 errors. Stock OCCT measured 0.0 mm³ internal and 0.0 mm³ bridge overlap. The Boolean counts were 1 and 4. Loaded sweep margin was 5.9427 mm. WLB pending = 0.
Failed checks — none.

Native run folder — E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227\ansys\F02_6c1c08080918
