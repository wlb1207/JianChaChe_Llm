# T3-R1 measurement and reproduction notes

engineering_release = false

[Interactive review](r1_review.html) · [Primary study](../deep_span_m3_blind_report.md) · [Initial schemes and LOBO](../deep_span_m2_core_report.md) · [Acceptance receipt](acceptance.json)

## Required acceptance checks

| Command group | Exit | Measured result | Seconds |
|---|---:|---|---:|
| m1_physics | 0 | PASS | 4.862 |
| m2_core | 0 | PASS | 4.134 |
| m3_blind | 0 | PASS | 1816.958 |
| pytest | 0 | 120 passed in 1852.66s (0:30:52) | 1855.955 |
| WLB | 0 | pending 0 | 0.186 |

The five suites supplied 120 passing tests, including double-seal preregistration. WLB reported 0 pending files and 11 remaining .esav slots. Both tracked diffs were empty. All new study outputs carry a research-only release lock. Eight upstream stock walkway input and deformation files omit the field. They remain byte-identical and are covered by the [native artifact index](native_artifact_index.csv).

The frozen trial set excludes the pre-freeze pilot files in `excluded_pilot_ledger_a`. Those 8 A1/A2 records contain 192 earlier rows and 2666.048 summed seconds under different protocol digests. Their recorded token and native counts were zero. They are outside the matched study and its cost ledger. Earlier probes and the T1 F06 reference limit claims of novelty. The blind condition refers to the inputs visible inside each trial.

## Independent Ledger A bridge coverage

| Bridge | Solved / 8 | Verified / 192 | L2 geometry passes | Lowest clear Z | Lightest verified, t |
|---|---:|---:|---:|---:|---:|
| F01 | 0 | 0 | 101 | 9.549260 | — |
| F02 | 1 | 8 | 104 | 3.949887 | 9.924426 |
| F03 | 5 | 18 | 79 | 1.250403 | 9.860039 |
| F04 | 0 | 0 | 137 | 4.011833 | — |
| F05 | 6 | 75 | 126 | 1.261181 | 9.124635 |
| F06 | 4 | 38 | 71 | 2.105189 | 10.261122 |
| F07 | 4 | 14 | 116 | 3.748573 | 15.133020 |
| F08 | 5 | 39 | 66 | 1.791750 | 12.323729 |
| F09 | 8 | 80 | 119 | 1.167355 | 13.496637 |
| F10 | 6 | 85 | 111 | 1.630190 | 14.809582 |
| F11 | 4 | 23 | 106 | 1.145035 | 16.864076 |
| F12 | 8 | 44 | 116 | 0.774353 | 18.405572 |

Each bridge received four arms with two seeds each. The smallest response only concerns designs that passed L2 geometry. The lowest mass uses the full feasibility gate. Failure counts overlap. See [bridge outcomes](ledger_a_bridge_outcomes.csv) for the recipes and individual constraints.

F01 had no verified result in Ledger A. Z exceeded 6.0 in 192 of 192 evaluations. Exactly one gate failed in 98 evaluations, with FRF_Z in 98.

F04 had no verified result in Ledger A. Z exceeded 6.0 in 170 of 192 evaluations. Exactly one gate failed in 98 evaluations, with FRF_Z in 87 and walking_floor in 11.

## Compact mechanism and reference probes

The reference calculations occurred after the native lock. They entered neither search ledger, the training data, the nomination rule nor the native queue. The reference receipt is [reference_check.json](reference_check.json).

The original F03 brief had 1,152,000 mm³ of lower-tie and tray overlap. Changing only ballast to zero removed that overlap and left Z at 11.11967. The externally supplied sections with the original ballast had 360,000 mm³ of overlap. These two observations use different sections.

The supplied zero-ballast design weighs 8.885053 t. Its first four modes were 0.716815, 1.242810, 2.560957, 3.911910 Hz. Its Z/Y peaks were 3.317279 and 0.299736, stress was 90.58633 MPa and the Ritz buckling factor was 4.29549. All geometric gates passed. The nominal and 105% stability factors of 1.419808 and 1.352727 both missed the 1.50 limit.

The lightest independently verified F03 design in Ledger A was 9.860039 t from A_A2_F03_719, evaluation 17. Its nominal and 105% factors were 1.577801 and 1.503249.

Original T1 F06 fast Z/Y were 2.557988 and 0.675191. The T1 native broadband peaks were 2.724032 and 0.677340. The previous steel-deck reference has its own tower definition. The R1 F06 trial starts from the registered hybrid brief. Its native nominee was selected from the independent A trials.

## What the surrogate and model actually did

The online PI-GP screened 1440 observations and abstained on 1396. Of 44 prospective positives, 1 violated a modeled target and 5 failed the full gate. All received independent physics and L2 checks. The bank admitted 1014 converged, geometry-clear observations. After updating at those points, 838 were still calibrating and 176 met the domain conditions.

These figures describe within-trial decisions. The grouped M2 benchmark had no conservative positives and the matched ablation saved zero real calls. The two denominators are different. See [prospective positives](pigp_prospective_positives.csv) for measured failures.

The 292 live calls returned 1628 slots. Among proposals processed before budget exhaustion, 702 invalid proposal slots were intercepted. Of 371 with a following turn, 224 had an L2-clear correction in the corresponding slot. The separate static check of 64 unused slots identified 3 clashes. There was no new trial evaluation, ranking or repair opportunity. See [all reply slots](live_proposal_slots.csv) and [surplus geometry](surplus_static_geometry.csv).

### Held-out performance by channel

Each entry uses the same 36 observations. The 12 outer tests held out whole bridges. The following table keeps each target in its own units. It compares actual prediction error with the nominal 95% intervals. The underlying [individual predictions](../m2_core/pigp_out_of_fold_predictions.json) include the training bridge IDs and sample indices for each prediction.

| Channel | PI-GP MAE | PI-GP RMSE | PI-GP R² | Covered / 36 | Lowest RMSE | Model |
|---|---:|---:|---:|---:|---:|---|
| stress_mpa | 36.117173 | 57.137649 | 0.062177 | 33 | 28.712521 | RandomForest |
| live_arm_ratio | 0.119686 | 0.188397 | 0.228723 | 34 | 0.098781 | Ridge_Poly |
| broadband_frf_z | 4.158822 | 5.079450 | -0.420435 | 34 | 3.605392 | RandomForest |
| broadband_frf_y | 1.510236 | 2.419952 | 0.402694 | 34 | 2.380126 | Pure_GP_NoPrior |
| lambda_cr | 0.794750 | 1.550542 | 0.754178 | 33 | 0.955490 | Ridge_Poly |
| wheel_kn | 1.136046 | 1.438201 | 0.254396 | 33 | 0.856617 | Ridge_Poly |

PI-GP improves on the direct GP in five RMSE channels. The direct GP has the lower Y error. The negative held-out Z R² limits reliance on the residual model near the acceleration threshold. The table of [all five models](held_out_by_channel.csv) includes bias and interval width.

### Live proposals and credited evaluations

| Arm | Returned | Surplus | Grammar or ID | Duplicate | Direct L1 | Range per trial | Clashes | Direct verified | Verified, all sources |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A3 | 288 | 0 | 84 | 0 | 204 | 0–12 | 202 | 1 | 4 |
| A4 | 530 | 19 | 31 | 11 | 469 | 15–20 | 146 | 157 | 171 |
| M_None | 275 | 18 | 20 | 5 | 232 | 15–20 | 65 | 75 | 82 |
| M_Shuffled | 265 | 10 | 16 | 8 | 231 | 14–20 | 60 | 88 | 95 |
| M_TrueCausalSoft | 270 | 17 | 15 | 3 | 235 | 15–20 | 63 | 95 | 102 |

Direct L1 counts are distinct proposals from live replies in each trial. A detected clash consumes a solved slot and prevents acceptance. The all-source totals also include factorial probes and seeded mutations. The [slot summary](live_proposal_breakdown.csv) separates returned slots, direct solves and verification. Direct counts can be lower than 16 when a Chief encounters repeated invalid actions. Two single-shot trials had no accepted full recipe. The primary report describes their protocol deviation and the additional mutation parents used in 19 other trials.

The draw pool also expanded for A_A4_F03_719. Every one of its 5 mutation draws selected a direct live parent. The trial remained unsolved. The change in the sampling pool still affects reproducibility from the original frozen driver.

The 19 single-shot trials with an expanded pool account for 4 solved trials. The sample cannot establish what would have happened under a direct-parent-only policy. The [ancestry table](live_recipe_ancestry.csv) retains each draw.

In Order_A, 60 of 60 prior lessons changed pairing in the placebo. 1 arrival had an empty prefix. The three treatments used independent model calls. A common source of eligible lessons controls the context across treatments. Sampling variation can affect the empty-prefix results too.

The placebo changed 60 action sets. Only 6 of 60 pairings changed source bridge. Most changes reassigned a remedy from a different verified design of the same earlier bridge. This narrows the interpretation of the placebo. The first-turn token counts matched in 12 of 12 arrivals. Later histories, responses and turn counts can differ. See [donor pairs](ledger_b_lesson_pairs.csv), [arrival times and prompts](ledger_b_prefix_exposure.csv) and [B evaluations](ledger_b_evaluations.csv).

## Native fidelity and rejected launches

| Channel | Mean absolute relative error | Minimum | Maximum |
|---|---:|---:|---:|
| stress_mpa | 0.39680% | 0.04708% | 0.72917% |
| live_arm_ratio | 0.16362% | 0.01540% | 0.32072% |
| f1_walk_hz | 1.04118% | 0.33656% | 1.62476% |
| broadband_frf_z | 5.24257% | 2.93737% | 8.23667% |
| broadband_frf_y | 2.49199% | 0.37285% | 7.44656% |
| lambda_cr | 74.89378% | 72.25167% | 77.24370% |
| wheel_kn | 0.06383% | 0.00002% | 0.13212% |

The preregistered selection first preferred a direct Chief topology change with a measured broadband failure and a GP update. It then ranked by mechanical risk. This selected demonstration cohort cannot estimate accuracy on a random bridge sample.

| Bridge | Original Z | Original Y | Original failed gates | Selected source | Turn | Eligible for 6.3.1 |
|---|---:|---:|---|---|---:|---|
| F02 | 9.769962 | 0.238963 | clash_guard, FRF_Z | LLM | 2 | Yes |
| F06 | 11.769595 | 0.354074 | clash_guard, FRF_Z | LLM | 4 | Yes |
| F10 | 4.158375 | 0.697798 | None | LLM | 2 | No |
| F11 | 3.620617 | 1.371740 | rail | LLM | 2 | No |

The [F02 trajectory](flagship_6_3_1_trajectory.md) includes the read-only diagnosis, the selected live Chief intervention, the PI-GP update and both physical fidelity levels. The [complete JSON](flagship_6_3_1_trajectory.json) binds the selection to the sealed trial.

Percentages use L3 as denominator. The low Ritz factors are conservative on these cases. Use the native results for comparisons of buckling strength. See the [launch inventory](native_solver_attempts.csv), [corrected F11 diagnosis](native_failure_F11.md) and [all native channels](l2_vs_l3_fidelity_table.csv).

## Supplemental solver repeats

These checks repeat stored inputs outside the experiment. They use no new model calls or native jobs. They cannot alter any saved GP bank, promotion or trial result.

The separate nominal repeat covered 3168 evaluations and 2837 distinct compiled designs. It recalculated exact deformed clearances for 703 verified observations and recomputed diagnostic tools for 175 patient designs covering 268 turns. The comparison of the listed fields recorded 0 rows with discrepancies. The full six-tool hash was identical in 268 turns. The uncertainty corner hash was identical in 268 turns.

The UQ repeat covered 1160 samples on 29 designs. 1160 load hashes matched. 0 acceptance decisions changed. The strict repeat retained 353 mismatches and 175 byte-identical response hashes. Reordered or tied labels matter for diagnosis even when the mechanical envelope is invariant.

An additional load-by-load reconstruction checked all 353 discrepant UQ samples. In 353, multiple loads attained a common extreme within the recorded tolerance. The originally identified cases were still co-extreme in 353 samples. The first repeat kept the name of the changed field and the response digest. The separate reconstruction recovers the actual alternative labels and allows a digest comparison.

[Nominal recheck](offline_recheck.json) · [UQ recheck](offline_uq_recheck.json) · [Load-by-load checks](governing_load_labels.json)

### Repeated measurements and exact labels

The nominal comparison applies a relative tolerance of 10⁻⁷ and an absolute tolerance of 10⁻⁹ to floating-point fields. Identities, categorical values, geometry flags, and the final gate have exact comparisons. The diagnostics row counts the selected designs per trial. Tool rows count the turns for those designs.

| Check | Examined | Matched | Mismatches |
|---|---:|---:|---:|
| cases | 3168 | 3168 | 0 |
| collisions | 3168 | 3168 | 0 |
| compiled_hash | 3168 | 3168 | 0 |
| diagnostics | 175 | 175 | 0 |
| failures | 3168 | 3168 | 0 |
| flags | 3168 | 3168 | 0 |
| frequencies | 3168 | 3168 | 0 |
| interface | 3168 | 3168 | 0 |
| scalar_thresholds | 3168 | 3168 | 0 |
| status | 3168 | 3168 | 0 |
| structural_hash | 3168 | 3168 | 0 |
| diagnose_geometry_and_clash | 268 | 268 | 0 |
| diagnose_modal_strain_energy | 268 | 268 | 0 |
| diagnose_stress_and_buckling_path | 268 | 268 | 0 |
| diagnose_wheel_and_overturn | 268 | 268 | 0 |
| probe_coupled_interaction | 268 | 268 | 0 |
| query_norm_dfm_and_uq | 268 | 268 | 0 |

The nominal repeat retained status **PASS**. The largest stress deviation was 0 MPa. The smallest verified structure and truck clearances were 258.745175 and 55.737555 mm. See [checks by field](offline_recheck_counts.csv) and [individual repeated observations](offline_recheck_rows.csv).

The UQ repeat retained status **DISCREPANCY**. Maximum stress drift was 9.75234e-10 MPa. Maximum Z and Y drift was 0 and 0. The additional reconstruction reproduced 353 of the 353 first-repeat response digests. The tie test combines 10⁻¹² absolute and 10⁻¹⁰ relative tolerance. The largest absolute gap between an original case and the repeated extreme was 1.86844e-10. The [label table](governing_load_labels.csv) retains both selected cases and the full set of tied cases.

### Sensitivity to the replay process

The original Ledger A uncertainty campaign used worker processes. The later nominee checks ran in the main process. The first audit repeated both cohorts in the main process. A follow-up called the identical replay function in one spawned Python worker. Both replays used the same recorded recipes and coordinates. No numerical tolerances, loads or geometry were adjusted.

| Cohort | Cases | Main hash matches original | Worker hash matches original | Worker hash matches main | Main discrepancies | Worker discrepancies | Identical decisions across all three |
|---|---:|---:|---:|---:|---:|---:|---:|
| A_UQ | 1000 | 15 | 1000 | 15 | 353 | 0 | 1000 |
| post_lock | 160 | 160 | 21 | 21 | 0 | 47 | 160 |

A byte-level difference can occur in a small floating-point term. A discrepancy here requires at least one changed field under the strict label and numerical tests. The sample-level responses and labels from the original study are left in place. The observed association with execution context does not isolate the arithmetic operation responsible. See the [comparison receipt](uq_execution_context.json) and the [three response digests per point](uq_execution_context.csv).

The spawned replay also had 47 strict label discrepancies. Of these, 47 had a tied extreme and 47 still had the original case at the extreme. The reconstruction matched 47 worker response digests. The [worker tie analysis](uq_context_labels.csv) reports every load involved. Each cohort reproduced all original response digests when replayed in its original process context. The two different contexts produced identical loads and feasibility decisions at every point.

### Additional verification costs

The trial cost ledger excludes the following independent computations. These repeats consumed no live tokens or native archive slots. Times sum measured task durations, including each active worker independently.

| Check | Nominal L1 | Nominal L2 | Perturbed solves | Seconds |
|---|---:|---:|---:|---:|
| Nominal and diagnostic repeats | 3168 | 3168 | 175 | 30170.871 |
| UQ repeat in main process | 29 | 29 | 1160 | 1929.909 |
| Load label reconstruction | 0 | 0 | 353 | 359.320 |
| UQ repeat in worker | 29 | 29 | 1160 | 1767.100 |
| Worker load label reconstruction | 0 | 0 | 47 | 44.943 |

Diagnostic repeats use one exact corner per selected design in each trial. A design can inform more than one turn. The separate label reconstruction recovers the envelope from load-specific fields and checks the extreme cases without adding a nominal trial.

[Nominal costs](offline_recheck_costs.csv) · [First UQ costs](offline_uq_costs.csv) · [First UQ inputs and comparisons](offline_uq_rows.csv)

## Reproducibility

The [acceptance receipt](acceptance.json) lists the exact executable, arguments, test names, timings, exit codes and command-output digests. The nominal replay is an additional check performed after those tests. It uses the same T1 mechanical implementation, so agreement measures repeatability. The separate native ANSYS and stock OCCT checks address fidelity.

Study SHA-256 — c99ec52d1ed0af13cd74516de0fb42cf9ee35037cdae3f0f821619a395ac63c7
Preregistration SHA-256 — a7557448ba4784465716981aef6b5ffa5a42806869e769714dcc0b43748b90d8
Full acceptance SHA-256 — 8096685a189e088c87072c7085ac02041f3245d143d7f909d98cbd8029e6b779
Runtime — `E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227`

The verified runtime copy is `verified_snapshots/c99ec52d1ed0af13cd74516de0fb42cf9ee35037cdae3f0f821619a395ac63c7.json`. The earlier runtime-root evidence file records a failed attempt. The verified copy and public [M3 evidence](../deep_span_m3_blind_evidence.json) are byte-identical. The research release flag remains false.
