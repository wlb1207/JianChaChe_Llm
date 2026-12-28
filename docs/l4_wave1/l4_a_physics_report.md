# L4-A Wave 1A physics evidence

engineering_release: false

The implementation calls the existing M1--M3 full 3-D graph and stock OCCT path.
Toy APDL decks, fake cubes, fixed buckling multipliers, and linear UQ formulas are absent.

Search cohort rows: 560. Independent OOS rows: 1400.
OOS sample overlap with search cohort: zero.

## Physical limits

- All four consistent-K_G errors are below 15% against the archived native values.
- F01/F04/custom candidates remain failed whenever a real M2/M3 gate fails, so no native confirmation is launched for a failed candidate.
- DFM weld-angle and wall-thickness checks are computed from graph data and are not replaced by constants.

## Candidate gate table

| bridge | status | L2 | DFM | stock clash | strict Z | strict Y | failures |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| F01 | L2_FAIL_HONEST | False | True | True | 9.989 | 0.218 | FRF_Z |
| F04 | L2_FAIL_HONEST | False | False | True | 5.695 | 0.530 |  |
| F02 | L2_PASS | True | True | True | 4.927 | 2.346 |  |
| F03 | L2_FAIL_HONEST | False | False | True | 2.432 | 0.208 |  |
| F05 | L2_PASS | True | True | True | 4.213 | 0.700 |  |
| F06 | L2_PASS | True | True | True | 4.495 | 0.563 |  |
| F07 | L2_FAIL_HONEST | False | False | True | 5.552 | 0.600 |  |
| F08 | L2_PASS | True | True | True | 2.698 | 0.605 |  |
| F09 | L2_FAIL_HONEST | False | False | True | 3.026 | 0.845 |  |
| F10 | L2_FAIL_HONEST | False | False | True | 3.933 | 0.460 |  |
| F11 | L2_FAIL_HONEST | False | False | True | 2.312 | 2.123 |  |
| F12 | L2_PASS | True | True | True | 1.778 | 1.355 |  |
| C01_ASYM_DUCT_26M | L2_FAIL_HONEST | False | False | True | 8.571 | 0.444 | FRF_Z |
| C02_DEEP_TWIN_OBS_38M | L2_FAIL_HONEST | False | False | True | 5.709 | 0.318 |  |

## Buckling benchmark

| bridge | old Ritz | consistent K_G | native ANSYS | old error % | new error % | states | screened |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| F02 | 4.355129 | 20.612849 | 19.138125 | 77.244 | 7.706 | 216 | 24 |
| F06 | 4.050136 | 14.756743 | 14.595962 | 72.252 | 1.102 | 216 | 24 |
| F10 | 2.717570 | 12.050357 | 11.375887 | 76.111 | 5.929 | 216 | 24 |
| F11 | 2.643248 | 10.499662 | 10.154087 | 73.969 | 3.403 | 216 | 24 |

## Native confirmations

| target | source | status | lambda_cr | graph beams | error |
| --- | --- | --- | ---: | ---: | --- |
| L4_F01_CRACKED | F01 | NOT_LAUNCHED_L2_GATE | None | None |  |
| L4_F04_CRACKED | F04 | NOT_LAUNCHED_L2_GATE | None | None |  |
| L4_CUSTOM_DFM_SPLICED | C01_ASYM_DUCT_26M | NOT_LAUNCHED_L2_GATE | None | None |  |

## UQ survival table

| bridge | search 40 passed | search survival % | OOS 100 passed | OOS survival % | 1% low damping passed | 1% Z | 1% Y |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| C01_ASYM_DUCT_26M | 0/40 | 0.0 | 0/100 | 0.0 | False | 17.137 | 0.445 |
| C02_DEEP_TWIN_OBS_38M | 23/40 | 57.5 | 60/100 | 60.0 | False | 11.003 | 0.319 |
| F01 | 0/40 | 0.0 | 0/100 | 0.0 | False | 19.972 | 0.218 |
| F02 | 40/40 | 100.0 | 100/100 | 100.0 | False | 7.967 | 2.461 |
| F03 | 40/40 | 100.0 | 100/100 | 100.0 | True | 4.807 | 0.208 |
| F04 | 25/40 | 62.5 | 69/100 | 69.0 | False | 10.864 | 0.531 |
| F05 | 40/40 | 100.0 | 100/100 | 100.0 | True | 4.534 | 0.701 |
| F06 | 40/40 | 100.0 | 100/100 | 100.0 | False | 8.905 | 0.564 |
| F07 | 24/40 | 60.0 | 65/100 | 65.0 | False | 11.074 | 0.599 |
| F08 | 40/40 | 100.0 | 100/100 | 100.0 | True | 3.718 | 0.606 |
| F09 | 40/40 | 100.0 | 100/100 | 100.0 | True | 3.793 | 0.847 |
| F10 | 40/40 | 100.0 | 100/100 | 100.0 | False | 7.753 | 0.460 |
| F11 | 40/40 | 100.0 | 100/100 | 100.0 | True | 4.538 | 2.176 |
| F12 | 27/40 | 67.5 | 77/100 | 77.0 | True | 1.798 | 1.362 |

## Evidence files

The CSV ledgers contain every real row, including failed rows and low-damping sensitivity rows.
The native table records a launch only after the full L2, stock OCCT, and DFM gates pass.

## Initial grammar scheme audit

Three distinct Level3Graph schemes were compiled for each requested bridge. The stock fabrication result is recorded separately below.

| bridge | schemes compiled | stock prepare pass | stock prepare failure |
| --- | ---: | ---: | --- |
| F01 | 3 | 0/3 | ValueError('no P17 path inside the surveyed underside') |
| F04 | 3 | 0/3 | ValueError('no P17 path inside the surveyed underside') |
| C01_ASYM_DUCT_26M | 3 | 3/3 |  |
| C02_DEEP_TWIN_OBS_38M | 3 | 3/3 |  |

## Explicit correlation limits

The three fallback decks match the saved APDL inputs byte for byte. All comparisons retain the archived settlement and case order. The signed full-DOF K_G calculation covers every native state. The separate M2 proof cases are excluded. These runs do not validate the 216-state target set or the blocked F01, F04 and custom candidates.

## Saved fallback native archives

| target | source | status | L2 K_G lambda | native lambda | error % | beams | graph cases | native states | static rst | errors | warnings |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| L4_F02_FALLBACK_NATIVE | F02 | NATIVE_SOLVED | 21.723443679578487 | 20.142881607411837 | 7.846752530110002 | 847 | 43 | 129 | 130 | 0 | 0 |
| L4_F05_FALLBACK_NATIVE | F05 | NATIVE_SOLVED | 18.983329882431576 | 18.73034948133356 | 1.3506443184636563 | 746 | 27 | 27 | 28 | 0 | 0 |
| L4_F06_FALLBACK_NATIVE | F06 | NATIVE_SOLVED | 12.970393335414522 | 12.975877686177034 | 0.04226574028478591 | 891 | 43 | 43 | 44 | 0 | 0 |

## Cross-solver envelopes

Static results use paired load sets and matched tare subtraction. FRFs use 1.35–3.30 Hz, 2% damping and a separate unit load at each landing. M2 uses its walking modes. Native results use 36 prestressed modes. Errors are absolute differences relative to the binary result.

| Source | Channel | L2 | Native | Error % |
| --- | --- | ---: | ---: | ---: |
| F02 | stress_mpa | 123.6442 | 123.3877 | 0.2078 |
| F02 | live_arm_ratio | 0.6029805 | 0.6016738 | 0.2172 |
| F02 | live_bay_ratio | 0.2404083 | 0.2435295 | 1.2816 |
| F02 | live_arm_mm | 12.33095 | 12.30423 | 0.2172 |
| F02 | live_bay_mm | 1.697884 | 1.719927 | 1.2816 |
| F02 | broadband_z_acc | 4.926907 | 5.56138 | 11.4086 |
| F02 | broadband_y_acc | 2.346009 | 2.230149 | 5.1951 |
| F02 | f1_walk_hz | 0.6476083 | 0.6501973 | 0.3982 |
| F05 | stress_mpa | 112.3838 | 112.4048 | 0.0187 |
| F05 | live_arm_ratio | 0.4960722 | 0.4973093 | 0.2488 |
| F05 | live_bay_ratio | 0.03565231 | 0.03799378 | 6.1628 |
| F05 | live_arm_mm | 13.89002 | 13.92466 | 0.2488 |
| F05 | live_bay_mm | 0.3676644 | 0.3918109 | 6.1628 |
| F05 | broadband_z_acc | 4.213455 | 4.466439 | 5.6641 |
| F05 | broadband_y_acc | 0.6995409 | 0.7050705 | 0.7843 |
| F05 | f1_walk_hz | 0.5797542 | 0.5827207 | 0.5091 |
| F06 | stress_mpa | 161.9658 | 161.8303 | 0.0837 |
| F06 | live_arm_ratio | 0.5583898 | 0.559289 | 0.1608 |
| F06 | live_bay_ratio | 0.05922365 | 0.05876907 | 0.7735 |
| F06 | live_arm_mm | 14.76941 | 14.79319 | 0.1608 |
| F06 | live_bay_mm | 1.062324 | 1.05417 | 0.7735 |
| F06 | broadband_z_acc | 4.495188 | 4.57946 | 1.8402 |
| F06 | broadband_y_acc | 0.5634032 | 0.5647419 | 0.2371 |
| F06 | f1_walk_hz | 0.4676876 | 0.4693789 | 0.3603 |

Channels at or above 6% relative error include F02/broadband_z_acc, F05/live_bay_ratio, F05/live_bay_mm.
