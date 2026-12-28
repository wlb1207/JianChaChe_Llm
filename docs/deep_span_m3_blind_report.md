# C2-T3-R1 bridge inspection vehicle study

engineering_release = false

## Scope and evidence

The campaign status is PASS. The preregistration SHA-256 is a7557448ba4784465716981aef6b5ffa5a42806869e769714dcc0b43748b90d8.
All designs are single-layer non-telescopic rail vehicles. Every trial uses its own budget of 24 distinct compiled physics hashes. Boarding geometry remains locked. The 1.35–3.30 Hz acceleration gate applies to both Z and Y at 2% damping. The independent L2 gate checks internal clash, portal access, loaded clearance and deck plate. Static utilization, mass, deflection, buckling, wheel, rail and overturn checks also apply.

The term blind refers to the cold trial inputs. The original 41-design catalogue is disjoint under the registered similarity test. Earlier campaigns, the supplied design probes and the T1 F06 example preclude a claim that nobody had seen the geometry. The excluded pilot directory does not contribute observations.

## Ledger A and independent Order A controls

| Arm | Solved trials | Verified / L1 | Mean first25 | Mean HV | Efficiency | Calls | Tokens | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A1_NSGA2 | 13 / 24 | 54 / 576 | 16.750 | 0.073434 | 9.375% | 0 | 0 | 6376.87 |
| A2_Strong_Rule_Heuristic | 16 / 24 | 195 / 576 | 11.458 | 0.101160 | 33.854% | 0 | 0 | 6885.62 |
| A3_SingleShot_Blind_LLM | 4 / 24 | 4 / 576 | 23.583 | 0.010727 | 0.694% | 24 | 111830 | 9448.02 |
| A4_Chief_6Tool_Surgical_LLM | 18 / 24 | 171 / 576 | 12.708 | 0.101921 | 29.688% | 106 | 960465 | 12087.15 |
| M_None | 8 / 12 | 82 / 288 | 13.333 | 0.088099 | 28.472% | 55 | 506012 | 6135.95 |
| M_Shuffled | 9 / 12 | 95 / 288 | 11.917 | 0.092531 | 32.986% | 53 | 557221 | 6003.59 |
| M_TrueCausalSoft | 9 / 12 | 102 / 288 | 11.833 | 0.090294 | 35.417% | 54 | 576192 | 5541.20 |

The first verified evaluation has index 1 through 24. Failures receive 25. Elapsed time to the first success is blank for unresolved trials. The 3-D HV is the normalized union of minimization boxes for mass in tonnes, stress in MPa and larger Z/Y acceleration. The reference is (24, 300, 6.6). Unsolved trials have zero dominated volume. Efficiency counts verified candidates divided by the fixed budget. Seconds are summed trial wall times, so overlapping Python trials contribute independently. Each wall time runs from the earliest trial start or live request through the recorded completion, including interruptions. The original trial timer and separate model latency are also exported. The interrupted F04 single-shot and Chief trials for seed 313 were both unsolved.

### Exploratory Ledger A contrasts

Each bridge supplies one difference averaged over the two paired seeds. These additional tests were specified after the trial run. Their family of 24 comparisons is separate from the preregistered twelve Ledger B tests. The full results are in ledger_a_paired_statistics.csv.

| Difference | Outcome | Mean | Bootstrap 95% CI | Sign-flip p | Holm p |
|---|---|---:|---:|---:|---:|
| A4 - A1 | solved_rate | 0.208333 | [0, 0.416667] | 0.1875 | 1 |
| A4 - A1 | first25 | -4.04167 | [-7.70833, -0.75] | 0.0625 | 0.5 |
| A4 - A1 | hv | 0.0284869 | [-0.00103531, 0.056545] | 0.0917969 | 0.642578 |
| A4 - A1 | eval_efficiency | 0.203125 | [0.123264, 0.282986] | 0.00390625 | 0.0820312 |
| A4 - A2 | solved_rate | 0.0833333 | [-0.0833333, 0.25] | 0.625 | 1 |
| A4 - A2 | first25 | 1.25 | [-3.75, 6.08333] | 0.6875 | 1 |
| A4 - A2 | hv | 0.000760377 | [-0.0295441, 0.0239054] | 0.974609 | 1 |
| A4 - A2 | eval_efficiency | -0.0416667 | [-0.145833, 0.0677083] | 0.507812 | 1 |
| A4 - A3 | solved_rate | 0.583333 | [0.333333, 0.833333] | 0.0078125 | 0.140625 |
| A4 - A3 | first25 | -10.875 | [-15.625, -6.33333] | 0.00195312 | 0.046875 |
| A4 - A3 | hv | 0.0911936 | [0.053774, 0.130991] | 0.00195312 | 0.046875 |
| A4 - A3 | eval_efficiency | 0.289931 | [0.168403, 0.420139] | 0.00195312 | 0.046875 |

## Live controls, active learning and repair

| Arm | Screened | Abstained | Admitted | Calibrating | Evolved | Intercepted / invalid | Healed / eligible |
|---|---:|---:|---:|---:|---:|---:|---:|
| A1 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 |
| A2 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 |
| A3 | 0 | 0 | 0 | 0 | 0 | 286 / 286 | 0 / 0 |
| A4 | 576 | 553 | 394 | 314 | 80 | 177 / 177 | 96 / 157 |
| M_None | 288 | 282 | 204 | 179 | 25 | 85 / 85 | 47 / 77 |
| M_Shuffled | 288 | 281 | 209 | 169 | 40 | 76 / 76 | 44 / 69 |
| M_TrueCausalSoft | 288 | 280 | 207 | 176 | 31 | 78 / 78 | 37 / 68 |

Of 1628 recipes in the original streamed responses, 64 arrived in slots beyond the 24th evaluation. These slots are identified in live_proposal_slots.csv. They received no L1 or L2 acceptance and do not enter the measured interception rates. The table also identifies duplicate proposals and the fate of every charged recipe.

### Single-shot continuation and protocol deviation

Of 24 A3 trials, 2 used fragments because all full recipes were rejected. The affected trials were A_A3_F04_313, A_A3_F01_719. Legal single actions and consecutive pairs were extracted in response order. Those evaluations are labelled seeded mutations. They are excluded from the count of direct Chief or blind suggestions.

In 19 further A3 trials, seeded mutations also drew from previous mutations. These trials deviate from the frozen direct-parent implementation. The continuation runner was added after preregistration. It used no additional live calls, tool outputs or feasibility ranking. The original protocol and wire receipts are preserved. The ancestry CSV identifies every parent, fragment, action ID and source hash and the verifier reproduces the seeded draws. The A3 comparison therefore describes the executed single-shot plus seeded-mutation policy. It cannot establish the performance of a uniform direct-parent-only policy.

Continuation source SHA-256 — 856e4400fccceed17ff26c030f33f796936fe98f07fb186a0e07c63d2a0864d6.

Each Chief trial includes a measured four-cell interaction and a separate perturbed diagnostic on each turn. In this fixed-budget comparison, every distinct candidate receives the real solve. The online bank accepts converged L2-clear cases, including mechanically infeasible cases. The latter are useful negative observations. Before and after errors are assimilation measurements at the new sample. Held-out errors appear in the M2 study. Failed grammar costs zero L1. A collision found in an analyzed graph costs one evaluation and cannot become verified or enter the bank. Repair means a valid, L2-clear candidate in the corresponding slot on the next turn. The rate is undefined when there was no next-turn opportunity.

## Prefix-only counterfactuals

Only Order_A with seed 313 ran in Ledger B. All three arms used independent live calls. The two memory treatments received the same eligible, ranked prior M_None contexts. The placebo permuted remedies among those contexts. Sources are restricted to completed earlier arrivals. A short or empty prefix can make the counterfactual identical. The population is twelve bridges, with no replication by trial turns.

Arrival order — F07, F02, F05, F03, F10, F11, F06, F01, F09, F04, F12, F08.

| Difference | Outcome | Mean | Bootstrap 95% CI | Sign-flip p | Holm p |
|---|---|---:|---:|---:|---:|
| M_TrueCausalSoft - M_None | solved_rate | 0.0833333 | [0, 0.25] | 1 | 1 |
| M_TrueCausalSoft - M_None | first25 | -1.5 | [-4, 0.583333] | 0.3125 | 1 |
| M_TrueCausalSoft - M_None | hv | 0.00219512 | [-0.013236, 0.0161509] | 0.777344 | 1 |
| M_TrueCausalSoft - M_None | eval_efficiency | 0.0694444 | [-0.0277778, 0.159722] | 0.222656 | 1 |
| M_TrueCausalSoft - M_Shuffled | solved_rate | 0 | [-0.25, 0.25] | 1 | 1 |
| M_TrueCausalSoft - M_Shuffled | first25 | -0.0833333 | [-2.25, 2.08333] | 1 | 1 |
| M_TrueCausalSoft - M_Shuffled | hv | -0.00223723 | [-0.0159485, 0.0120707] | 0.783203 | 1 |
| M_TrueCausalSoft - M_Shuffled | eval_efficiency | 0.0243056 | [-0.0173611, 0.0729167] | 0.4375 | 1 |
| M_Shuffled - M_None | solved_rate | 0.0833333 | [0, 0.25] | 1 | 1 |
| M_Shuffled - M_None | first25 | -1.41667 | [-4.75, 2.08333] | 0.5 | 1 |
| M_Shuffled - M_None | hv | 0.00443235 | [-0.0107044, 0.0194429] | 0.597656 | 1 |
| M_Shuffled - M_None | eval_efficiency | 0.0451389 | [-0.0625, 0.145833] | 0.492188 | 1 |

All 4,096 sign flips were enumerated for each contrast. Holm correction spans the twelve tests. 0 tests reached adjusted p ≤ 0.05. The confidence intervals use 30,000 paired bootstrap draws. 1 arrivals received no mismatched remedy. A negative difference favors the first arm on first25, and a positive one favors it for the other outcomes. The shared prefixes and single arrival order limit causal interpretation of these exploratory estimates.

## Simultaneous uncertainty

Each available nominal winner uses the registered 16 corners and 24 independently stratified LHS points. The same structure retains its modal basis and factorized stiffness, with loads, support displacements, Ritz buckling, clearance and damped responses evaluated at each point. A measured survival below 95% activates an additional search. The same 40 points select and assess the alternative, so the hardened rate is exploratory and may be optimistic.

| Bridge | Nominal | Alternative | Δ mass, t | Result |
|---|---:|---:|---:|---|
| F01 | — | — | — | no verified nominal |
| F02 | 1.000 | 1.000 | 0.00000 | target reached |
| F03 | 1.000 | 1.000 | 0.00000 | target reached |
| F04 | — | — | — | no verified nominal |
| F05 | 1.000 | 1.000 | 0.00000 | target reached |
| F06 | 1.000 | 1.000 | 0.00000 | target reached |
| F07 | 0.600 | 0.725 | 0.11992 | below target |
| F08 | 1.000 | 1.000 | 0.00000 | target reached |
| F09 | 0.600 | 1.000 | 0.00000 | target reached |
| F10 | 0.750 | 1.000 | -0.46512 | target reached |
| F11 | 0.575 | 1.000 | 1.04573 | target reached |
| F12 | 0.750 | 1.000 | 0.10393 | target reached |

## Native confirmation

All four nominees were locked before any native export. Stock STEP collision metrics, T1 Boolean unions and loaded sweeps are separate measurements. Relative differences are 100 times the absolute L2 versus L3 difference divided by the absolute L3 measurement.

| Bridge | Stratum | Stress, MPa | Live arm | f1, Hz | Z | Y | λcr | Wheel, kN | A / B | Sweep, mm | Pass |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| F02 | compact | 144.27324 | 0.65192 | 0.64123 | 4.17439 | 2.73804 | 19.13813 | 12.37204 | 1 / 4 | 5.9427 | True |
| F06 | asymmetric | 162.01993 | 0.45993 | 0.42148 | 2.61358 | 0.40781 | 14.59596 | 13.13482 | 1 / 4 | 6.6575 | True |
| F10 | triple | 138.63553 | 0.68623 | 0.42569 | 2.36540 | 1.01066 | 11.37589 | 13.05636 | 1 / 4 | 6.6704 | True |
| F11 | quad | 159.55521 | 0.70271 | 0.40803 | 2.11111 | 1.93265 | 10.15409 | 12.44365 | 1 / 4 | 6.8541 | True |

The observed L2 to L3 false-pass rate was 0.00%. Wilson 95% interval [0.000%, 48.989%]. This small, selected sample cannot support engineering release.

### Limits of the comparison

The L2 and L3 buckling factors differ by 72.25% to 77.24% relative to L3. The reduced and native buckling factors should be reported separately. The 1% and 3% damping results below are sensitivity checks outside the 2% decision.

| Nominee | L2 λcr | Native λcr | Z, 1% | Y, 1% | Z, 3% | Y, 3% |
|---|---:|---:|---:|---:|---:|---:|
| F02 | 4.35513 | 19.13813 | 8.16314 | 2.91767 | 3.88215 | 2.50245 |
| F06 | 4.05014 | 14.59596 | 3.12323 | 0.40809 | 2.54625 | 0.40734 |
| F10 | 2.71757 | 11.37589 | 2.50921 | 1.01639 | 2.21548 | 1.00130 |
| F11 | 2.64325 | 10.15409 | 4.13597 | 1.97143 | 1.45251 | 1.87329 |

### Additional L1/L2 robustness checks on the locked designs

The primary UQ selection and stratified native selection differ on 4 of 4 bridges. The post-lock study uses the same 40 perturbations and hardening algorithm. Only the original locked designs have native evidence. Any alternative in this table is an exploratory L1/L2 measurement and has no effect on promotion, trial budgets or the Ledger B prefixes.

| Bridge | Locked design | Alternative | Δ mass, t | 95% target after search |
|---|---:|---:|---:|---|
| F02 | 100.0% | 100.0% | 0.000000 | True |
| F06 | 100.0% | 100.0% | 0.000000 | True |
| F10 | 100.0% | 100.0% | 0.000000 | True |
| F11 | 100.0% | 100.0% | 0.000000 | True |

### Solver invocations and receipts

The 4 distinct locked designs required 7 MAPDL invocations. 3 launches were rejected. Their elapsed MAPDL time was 854 s. The four promoted designs are the denominator for fidelity. The launch log is native_solver_attempts.csv.

| Target | Units | Elapsed, s | Warnings | Errors | Archived .esav | Disposition |
|---|---|---:|---:|---:|---:|---|
| F02_6c1c08080918 | mm N tonne s | 215 | 0 | 0 | 1 | ACCEPTED |
| F06_0af270991b2e | mm N tonne s | 206 | 0 | 0 | 1 | ACCEPTED |
| F10_3293bbb15c65 | mm N tonne s | 246 | 0 | 0 | 1 | ACCEPTED |
| F11_np2_warning | mm N tonne s | 276 | 219 | 0 | 0 | REJECTED |
| F11_retry_np1 | mm N tonne s | 300 | 219 | 0 | 0 | REJECTED |
| F11_retry_np1_receipted | mm N tonne s | 278 | 219 | 0 | 0 | REJECTED |
| F11_90864bd51760 | cm daN tonne s | 263 | 0 | 0 | 1 | ACCEPTED |

An element coefficient ratio of 1.498321e+08 triggered the F11 warnings. Expressing the same equations in cm, daN, tonnes and seconds reduced it to 1498321. The conditioning plan and comparison limits were sealed after diagnosis and before the last launch. All reported observables were converted back to the original units. The original warning-bearing results remain ineligible for acceptance. The earlier force imbalance diagnosis is withdrawn. It paired load sets in sorted JSON key order. The corrected load order reproduces the original deck byte for byte. See native_failure_F11.md for the rejected command records, the diagnostic log-check bypass and the numerical comparison. The original failed snapshot is preserved.

Conditioning plan SHA-256 — 12169078344ea70f9d1fbe5315e4ddc3e10652f981c7d2c5187eb15b8a765737.

## Cost reconciliation

The master table counts distinct native designs in L3 and all MAPDL invocations in L3_launches. The native wall interval ends after Boolean verification. It includes interruptions and begins at the recorded attempt start, or at the original CAD folder creation for the recovered run. The column wall_clock_s also includes the measured nomination recheck and the separately itemized post-lock UQ run. The perturbation count covers the Chief corner probes and both UQ cohorts. A nominal exposure is counted once in each of L1 and L2 when both checks are applied. These sums exclude offline replay, reporting, and the separate M2 study.

| Stage | L0 | L1 | L2 | L3 | Launches | Perturbations | Prompt | Completion | Total tokens | Wall, s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 3814 | 2304 | 2304 | 0 | 0 | 106 | 837519 | 234776 | 1072295 | 34797.65 |
| B | 932 | 864 | 864 | 0 | 0 | 162 | 1375332 | 264093 | 1639425 | 17680.74 |
| A_UQ | 47 | 42 | 42 | 0 | 0 | 1000 | 0 | 0 | 0 | 1939.81 |
| native | 4 | 8 | 8 | 4 | 7 | 160 | 0 | 0 | 0 | 13900.70 |
| All | 4797 | 3218 | 3218 | 4 | 7 | 1428 | 2212851 | 498869 | 2711720 | 68318.90 |

## Reproducibility

Runtime root — E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227
Verified live receipts — 292
Pending WLB entries — 0

The current public evidence is docs/deep_span_m3_blind_evidence.json. Its identical read-only runtime copy is in verified_snapshots with the embedded SHA-256 as its filename. The earlier evidence.json at the runtime root records the superseded failed attempt.

Every CSV row carries the release lock. The JSON evidence includes the hashes of all exported tables and individual runtime traces. The native artifact index also binds the two upstream T1 walkway intermediates per design that have no release field to their non-release proof. Their original bytes are unchanged.
