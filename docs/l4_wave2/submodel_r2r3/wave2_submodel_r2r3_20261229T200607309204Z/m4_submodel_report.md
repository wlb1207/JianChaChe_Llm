# R2-R3 welded hot-spot screening

Reference screening only. As-welded steel uses full signed hot-spot ranges and an assumed detail FAT class. Modified Goodman is confined to unwelded parent material. No certified life or engineering release.

reference_screening_only=True  engineering_release=False

One matched working-envelope excursion per detail. No measured operating counts. Parked and proof states are excluded from fatigue.

IIW (Hobbacher 2016) structural hot-spot normal stress, as-welded steel. High residual tension assumed. Full range, m=3/5, no cutoff. FAT 90 load-carrying fillet or FAT 100 subject to detail classification. GB 50017-2017 ch.16 and GB/T 3811-2008 require separate detail and duty checks. No conversion of nominal GB categories into IIW hot-spot classes.

Each row gives the largest damage at a fixed physical surface path. Ranges are peak minus matched tare in absolute value. The equivalent range gives the same damage over the listed count.

| Vehicle | Joint | Path | FAT | Wall (mm) | Cycles | Equivalent range (MPa) | D | DFM |
|---|---|---|---:|---:|---:|---:|---:|---|
| M1_L3_FISHBELLY_35_4M | w2_root | R_C1 | 90 | 8 | 1 | 21.95926 | 1.264231e-09 | True |
| M1_L3_FISHBELLY_35_4M | w2_stay | XP_A | 90 | 8 | 1 | 38.39119 | 2.064884e-08 | True |
| M1_L3_FISHBELLY_35_4M | w2_splice | R_RIB_B | 90 | 8 | 1 | 21.47871 | 1.131822e-09 | True |
| C02_DEEP_TWIN_OBS_38M | w2_root | L_C1 | 90 | 8 | 1 | 11.66186 | 5.340428e-11 | True |
| C02_DEEP_TWIN_OBS_38M | w2_stay | XM_A | 90 | 8 | 1 | 13.41923 | 1.077397e-10 | True |
| C02_DEEP_TWIN_OBS_38M | w2_splice | L_RIB_B | 90 | 8 | 1 | 15.26422 | 2.051688e-10 | True |

## Counted cycles at the governing path

Signed hot-spot stresses are in MPa. The full absolute difference drives each Miner term. A zero range contributes no damage and has no finite curve life.

| Vehicle | Joint | Path | Case | n | Loaded | Tare | Range | m | N | n/N |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| M1_L3_FISHBELLY_35_4M | w2_root | R_C1 | working_peak | 1 | 51.03108 | 72.99035 | 21.95926 | 5 | 7.909947e+08 | 1.264231e-09 |
| M1_L3_FISHBELLY_35_4M | w2_stay | XP_A | working_peak | 1 | -19.57137 | 18.81982 | 38.39119 | 5 | 4.842888e+07 | 2.064884e-08 |
| M1_L3_FISHBELLY_35_4M | w2_splice | R_RIB_B | working_peak | 1 | -64.90683 | -43.42812 | 21.47871 | 5 | 8.83531e+08 | 1.131822e-09 |
| C02_DEEP_TWIN_OBS_38M | w2_root | L_C1 | working_peak | 1 | 34.08958 | 22.42772 | 11.66186 | 5 | 1.872509e+10 | 5.340428e-11 |
| C02_DEEP_TWIN_OBS_38M | w2_stay | XM_A | working_peak | 1 | 56.70705 | 43.28782 | 13.41923 | 5 | 9.28163e+09 | 1.077397e-10 |
| C02_DEEP_TWIN_OBS_38M | w2_splice | L_RIB_B | working_peak | 1 | -37.8939 | -22.62968 | 15.26422 | 5 | 4.874036e+09 | 2.051688e-10 |

## Splice response

Each force vector follows the bolt order in the joint record. Changes include direct tension and possible prying. Contact maxima are at the detection points.

| Vehicle | Case | State | Pressure (MPa) | Penetration (mm) | Opening (mm) | Slide (mm) | Bolt forces (N) | Change from preload (N) |
|---|---|---|---:|---:|---:|---:|---|---|
| M1_L3_FISHBELLY_35_4M | working_peak | preload | 174.9836 | 0.0004247176 | 0.0006377494 | 6.067364e-14 | 110000, 110000, 110000, 110000 | — |
| M1_L3_FISHBELLY_35_4M | working_peak | loaded | 174.0815 | 0.0004225278 | 0.0006001414 | 0.001180316 | 110001, 110000.9, 110001.1, 110001.1 | 0.960938, 0.875, 1.132812, 1.125 |
| M1_L3_FISHBELLY_35_4M | working_peak | tare | 175.3844 | 0.0004256903 | 0.0007917762 | 0.0009047134 | 110000.1, 110000.1, 110000.2, 110000.2 | 0.117188, 0.09375, 0.195312, 0.171875 |
| C02_DEEP_TWIN_OBS_38M | working_peak | preload | 174.9836 | 0.0004247176 | 0.0006377494 | 6.067473e-14 | 110000, 110000, 110000, 110000 | — |
| C02_DEEP_TWIN_OBS_38M | working_peak | loaded | 173.5251 | 0.0004211773 | 0.0003238207 | 6.304017e-05 | 110001.2, 110001.2, 110001.3, 110001.2 | 1.1875, 1.15625, 1.265625, 1.226562 |
| C02_DEEP_TWIN_OBS_38M | working_peak | tare | 175.2457 | 0.0004253536 | 0.0007314724 | 0.0002804184 | 110000.2, 110000.2, 110000.2, 110000.2 | 0.1875, 0.171875, 0.226562, 0.21875 |

## Review limits

R1 plate and stay stock control the geometry. The two R2 flagships have no portal diaphragm or doubler. A tapered reinforcement is included only when present in the shop.
The weld ramps and washer load footprints are shell idealisations. Bolt preload, the thickness exponent, FAT class and duty counts need project confirmation.
The fixed pretension direction limits large bolt rotations. Review clamp force, slip, penetration, local mesh convergence and both signs of the cut reactions.
Fabrication screens passed weld access for all included details. No weld-root, bolt-thread, multiaxial, low-cycle or final code acceptance is implied.
