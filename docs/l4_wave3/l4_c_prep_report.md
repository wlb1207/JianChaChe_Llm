# Blind24-L4 deterministic preparation

Protocol `Blind24-L4-v1` was sealed at 2026-12-28T20:32:29+00:00 before mesh qualification and any trial.
The preregistration SHA-256 is `fe57e04d2c66c9854ded822403730b77426de77657ff94e1e8361f3a868f3fd4`.
Research only. `engineering_release: false`. No online model, external solver or engineering approval.

## Geometry and accounting

| Section | Sites | 2 rails | 3 rails | 4 rails | Span range (m) | Custom with underside ducts |
|---|---:|---:|---:|---:|---:|---:|
| box | 6 | 2 | 2 | 2 | 17.504–46.030 | 0 |
| 五肋T梁 | 6 | 2 | 2 | 2 | 18.802–48.500 | 0 |
| 双箱阶梯底 | 6 | 2 | 2 | 2 | 19.660–43.778 | 0 |
| polyline | 6 | 2 | 2 | 2 | 15.500–45.653 | 6 |

Each site has a distinct span outside the 14 historical spans. Only geometry and connected mesh compilation could reject a draw. Custom profiles use explicit closed edges and obstacle prisms. Slope enters the paired load cases. The eight steering orders are sealed for later stress trials.

The physical ledger charges **274 / 288** evaluations. The 273 validated readings contain 58,968 full-DOF signed buckling pencils. The maximum per bridge across all nine streams was 12 / 12. There were 12 compile-only rejections. No solution was inferred from a neighboring design.

Each trial queried six distinct designs. All methods started from the same three fixed designs. The rule searched three measured repair steps. The evolutionary arm used three steady-state offspring with constrained fronts, crowding, tournaments, crossover and mutation. The causal arm shared the first two rule steps and could replace the last with one prefix transfer per order. A previously evaluated design was available only after an identical site and physical design request.

### Interruption and prospective technical amendment

After 52 stored readings, the fifth call on B18 returned but failed exact score validation before persistence. This call counts against B18. Its response and duration are unavailable. Mixed array and native summation reproduced a final-bit difference on an independent fixture. The continuation converts to the serialized scalar types before scoring and keeps exact replay equality. The thresholds, controller scoring, sampling and hypotheses stayed fixed.

The second seal `5a38fea37613878c0c900e83abf871e22021084423484ceacc867a7ecc0f85a3` at 2026-12-28T20:56:07.923599+00:00 binds the original source snapshot, ledger prefix and pending reservation. The first new solve repeated the identical physical design and was charged separately. The cap contingency stops transfer and uses the original local sixth step. It triggered 1 times. Elapsed time from the first request through analysis was 5925.99 s, including the interruption. The two invocations were sequential.

## Strict results

| Method | Passed cells / 72 | A / B / C out of 24 | All orders / 24 | Selected kg | Passing kg | Queries | Charged FEAs | Cold s/trial | 1% margin mean / worst | Strict and 1% passes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Strong_Rule | 3 (4.17%) | 1 / 1 / 1 | 1 | 13990.4 | 13047.1 | 6 | 145 | 119.52 | -8.877 / -19.153 | 0 |
| NSGA_II | 6 (8.33%) | 2 / 2 / 2 | 2 | 13415.8 | 13035.9 | 6 | 72 | 122.58 | -8.488 / -19.159 | 3 |
| Causal_Rule_Heuristic | 0 (0.00%) | 0 / 0 / 0 | 0 | 13952.6 | — | 6 | 57 | 118.28 | -8.746 / -19.159 | 0 |

Selected kg and 1% margins include the least-violating design on failed trials. Passing kg is a descriptive subset. First-use charges depend on execution order. Cold seconds sum the measured compile and evaluation times for six distinct designs per trial, counting reused timings at full cost. Validated measurements took 5421.26 s. The campaign loop took 4499.87 s including replay and control overhead in this invocation.

The primary gate requires stress ≤250 MPa, strength utilization ≤0.90, both deflection ratios ≤1, both 2% peaks ≤6.0 mm/s²/N across 1.35–3.30 Hz and minimum full-state signed buckling factor ≥2.2. Seat reaction must be positive and minimum rail reaction ≥6 kN, with the site wheel limit and nominal, proof and parked overturning factors ≥1.50, 1.50 and 1.25. Other gates cover walking frequency, stiffness, portal, interface, deck plate, fabrication and zero internal penetration. Unloaded and loaded clearance require ≥150 mm for the structure and positive truck clearance against all site prisms, using certified bounds or exact distance. The separate 1% audit is 6.0 minus the worse peak in mm/s²/N. Negative margins are exceedances.

### Failure counts for selected designs

- Strong_Rule recorded FRF_Z 45, clash_guard 15, dfm 33, strength 18.
- NSGA_II recorded FRF_Z 51, clash_guard 9, dfm 30, overload 3, overturn 3, rail 3, strength 9, walking_floor 3.
- Causal_Rule_Heuristic recorded FRF_Y 5, FRF_Z 45, clash_guard 14, dfm 32, strength 18, walking_floor 2.

A cell may fail several gates. The modal ledger groups the controlling mode into six channels and preserves zero independent splice energy. Governing peak and diagnosis are retained per design.

## Preregistered paired contrasts

The three orders were averaged within each bridge. Every contrast has **24 bridge clusters**. Differences are A minus B. Positive pass differences and negative mass differences favor A on that individual metric. Intervals are paired percentile bootstrap intervals with 20,000 resamples. Two-sided exact sign flips count all 16,777,216 assignments including ties. Holm adjusts the six deterministic tests jointly at 0.05. The library's Monte Carlo audit is retained separately.

| A | B | Endpoint | Δ | Paired 95% CI | Raw p | Holm p | Higher / tie / lower | Holm decision |
|---|---|---|---:|---:|---:|---:|---:|---|
| Causal_Rule_Heuristic | Strong_Rule | pass (pp) | -4.167 | [-12.500, +0.000] | 1 | 1 | 0 / 23 / 1 | retain |
| Causal_Rule_Heuristic | NSGA_II | pass (pp) | -8.333 | [-20.833, +0.000] | 0.5 | 1 | 0 / 22 / 2 | retain |
| Strong_Rule | NSGA_II | pass (pp) | -4.167 | [-12.500, +0.000] | 1 | 1 | 0 / 23 / 1 | retain |
| Causal_Rule_Heuristic | Strong_Rule | mass (kg) | -37.754 | [-169.577, +85.448] | 0.5817871094 | 1 | 6 / 10 / 8 | retain |
| Causal_Rule_Heuristic | NSGA_II | mass (kg) | +536.786 | [+110.778, +959.105] | 0.02379226685 | 0.1189613342 | 14 / 1 / 9 | retain |
| Strong_Rule | NSGA_II | mass (kg) | +574.540 | [+198.759, +944.581] | 0.007866382599 | 0.04719829559 | 17 / 1 / 6 | reject |

A retained null does not establish equivalence. These are synthetic, stratified sites. Within-stream learning couples later sites to earlier ones, so the paired sign-flip analysis is a protocol check conditional on exchangeability, with no independent population validation.

## Causal transfer audit

The scheduler replayed 9 isolated streams and 216 records. The three causal graphs started empty. They promoted 55 zero-clash, measured improvements and applied 66 transfers. 16 became selected designs. The diagnosis score improved 52 times, tied 0 times and worsened 14 times. The breaker flagged 29 negative events including 6 induced clashes. A card may describe partial progress on a failed site. Only the complete strict gate counts toward pass rate.

The four preregistered future arms `M_Causal`, `M_Shuffled`, `M_None`, `SingleShot_LLM` have no observations or p-values. No conclusion about model performance follows.

Use `--offline` to recompile the initial meshes, replay all decisions and prefixes, recompute the statistics, and compare the sealed files without another response solve.
