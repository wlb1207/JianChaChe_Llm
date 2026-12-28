# C2-T3-R1 initial schemes and held-out surrogate study

engineering_release = false

36 initial graphs span 12 bridge groups. 36 converged, geometrically eligible observations enter the benchmark. The other 0 do not enter fitting or scoring.
Every outer test bridge is absent from model fitting and from inner bridge-level scale calibration. The residual GP uses a closed-form truss and two-mode prior. The direct GP has a zero mean function.
The aggregate MAE and RMSE pool six channels in their original units. R² uses the sum of within-channel total sums of squares. See the per-channel CSV for physical interpretation.
Conservative false passes require all six one-sided probabilities to reach 0.95. The denominator is the number of unsafe six-channel observations. A blank denominator means the rate is undefined. The full vehicle gate also checks geometry, overturning, reactions and other constraints.

| Model | MAE | RMSE | R² | PICP | False passes / unsafe |
|---|---:|---:|---:|---:|---:|
| Raw_Analytical_Basis | 29.857 | 68.482 | -6.9901 | 0.93519 | 0 / 27 |
| Ridge_Poly | 6.0117 | 14.502 | 0.64172 | 0.93981 | 0 / 27 |
| Pure_GP_NoPrior | 8.0985 | 26.314 | -0.17967 | 0.93056 | 0 / 27 |
| RandomForest | 5.0468 | 11.885 | 0.75934 | 0.93056 | 0 / 27 |
| PI-GP | 7.3061 | 23.455 | 0.062712 | 0.93056 | 0 / 27 |

## Matched screening audit

OFF used 36 full static and geometry checks in 492.058 s. ON used 36 in 488.172 s and saved 0 calls. Both used 36 compiled modal bases. Timings cover preparation through decision, excluding offline training and scheme generation.
The gate abstained on 36 designs. OFF verified 7 and ON verified 7. The online updates below use a fresh bank per bridge. Their before/after errors measure assimilation at the newly observed point. Only LOBO measures generalization.

Full record digest `085980c3fe3d0e1ddc31094e995b47c6835b1c10b0ea492985dc1a4225c78eaa`.
