# V4-PROD welded hot-spot screening

Reference screening only. As-welded steel uses full signed hot-spot ranges and an assumed detail FAT class. Modified Goodman is confined to unwelded parent material. No certified life or engineering release.

reference_screening_only=True  engineering_release=False

One matched working-envelope excursion per detail. No measured operating counts. Parked and proof states are excluded from fatigue.

IIW (Hobbacher 2016) structural hot-spot normal stress, as-welded steel. High residual tension assumed. Full range, m=3/5, no cutoff. FAT 90 load-carrying fillet or FAT 100 subject to detail classification. GB 50017-2017 ch.16 and GB/T 3811-2008 require separate detail and duty checks. No conversion of nominal GB categories into IIW hot-spot classes.

Each row gives the largest damage at a fixed physical surface path. Ranges are peak minus matched tare in absolute value. The equivalent range gives the same damage over the listed count.

| Vehicle | Joint | Path | FAT | Wall (mm) | Cycles | Equivalent range (MPa) | D | DFM |
|---|---|---|---:|---:|---:|---:|---:|---|
| M1_L3_FISHBELLY_35_4M | w2_root | R_C1 | 90 | 8 | 1 | 21.95931 | 1.264244e-09 | True |
| M1_L3_FISHBELLY_35_4M | w2_stay | XP_A | 90 | 8 | 1 | 38.39124 | 2.064897e-08 | True |
| M1_L3_FISHBELLY_35_4M | w2_splice | L_CROWN | 90 | 8 | 1 | 68.18452 | 2.174202e-07 | True |
| C02_DEEP_TWIN_OBS_38M | w2_root | L_C1 | 90 | 8 | 1 | 11.66182 | 5.340347e-11 | True |
| C02_DEEP_TWIN_OBS_38M | w2_stay | XM_A | 90 | 8 | 1 | 13.41932 | 1.077433e-10 | True |
| C02_DEEP_TWIN_OBS_38M | w2_splice | R_RIB_B | 90 | 8 | 1 | 55.86216 | 1.195627e-07 | True |

## Counted cycles at the governing path

Signed hot-spot stresses are in MPa. The full absolute difference drives each Miner term. A zero range contributes no damage and has no finite curve life.

| Vehicle | Joint | Path | Case | n | Loaded | Tare | Range | m | N | n/N |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| M1_L3_FISHBELLY_35_4M | w2_root | R_C1 | working_peak | 1 | 51.60138 | 73.56069 | 21.95931 | 5 | 7.909867e+08 | 1.264244e-09 |
| M1_L3_FISHBELLY_35_4M | w2_stay | XP_A | working_peak | 1 | -19.74361 | 18.64763 | 38.39124 | 5 | 4.842856e+07 | 2.064897e-08 |
| M1_L3_FISHBELLY_35_4M | w2_splice | L_CROWN | working_peak | 1 | -137.6681 | -69.48363 | 68.18452 | 3 | 4599389 | 2.174202e-07 |
| C02_DEEP_TWIN_OBS_38M | w2_root | L_C1 | working_peak | 1 | 34.12092 | 22.45909 | 11.66182 | 5 | 1.872537e+10 | 5.340347e-11 |
| C02_DEEP_TWIN_OBS_38M | w2_stay | XM_A | working_peak | 1 | 58.20775 | 44.78843 | 13.41932 | 5 | 9.28132e+09 | 1.077433e-10 |
| C02_DEEP_TWIN_OBS_38M | w2_splice | R_RIB_B | working_peak | 1 | -144.6641 | -88.80197 | 55.86216 | 3 | 8363815 | 1.195627e-07 |

## Splice response

Each force vector follows the bolt order in the joint record. Changes include direct tension and possible prying. Contact maxima are at the detection points.

| Vehicle | Case | State | Pressure (MPa) | Penetration (mm) | Opening (mm) | Slide (mm) | Bolt forces (N) | Change from preload (N) |
|---|---|---|---:|---:|---:|---:|---|---|
| M1_L3_FISHBELLY_35_4M | working_peak | preload | 249.3452 | 0.0004841655 | 0.0009968135 | 1.95841e-05 | 155000, 155000, 155000, 155000 | — |
| M1_L3_FISHBELLY_35_4M | working_peak | loaded | 250.4287 | 0.0004862692 | 0.003689474 | 0.01415853 | 154999.1, 154998.4, 154991.7, 154992.1 | -0.890625, -1.609375, -8.328125, -7.890625 |
| M1_L3_FISHBELLY_35_4M | working_peak | tare | 249.7541 | 0.0004849594 | 0.002022962 | 0.01161457 | 154997.6, 154997.5, 154994, 154994.2 | -2.375, -2.5, -6.03125, -5.78125 |
| C02_DEEP_TWIN_OBS_38M | working_peak | preload | 252.2995 | 0.0004899019 | 0.001113249 | 4.348814e-05 | 155000, 155000, 155000, 155000 | — |
| C02_DEEP_TWIN_OBS_38M | working_peak | loaded | 788.4706 | 0.001531011 | 0.3911529 | 0.009432411 | 154995.2, 155010.1, 164838, 165277 | -4.8125, 10.125, 9837.984, 10277.03 |
| C02_DEEP_TWIN_OBS_38M | working_peak | tare | 847.5025 | 0.001645636 | 0.221475 | 0.006888017 | 154988.7, 154987.9, 158040.7, 158287.8 | -11.32812, -12.09375, 3040.688, 3287.844 |

## Review limits

R1 plate and stay stock control the geometry. The two V4 flagships have no portal diaphragm or doubler. A tapered reinforcement is included only when present in the shop.
The weld ramps and washer load footprints are shell idealisations. Bolt preload, the thickness exponent, FAT class and duty counts need project confirmation.
The fixed pretension direction limits large bolt rotations. Review clamp force, slip, penetration, local mesh convergence and both signs of the cut reactions.
Fabrication screens passed weld access for all included details. No weld-root, bolt-thread, multiaxial, low-cycle or final code acceptance is implied.
