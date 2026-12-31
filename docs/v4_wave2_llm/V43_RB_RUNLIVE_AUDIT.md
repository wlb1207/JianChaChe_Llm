# V4.3 Wave 2 live run audit

`engineering_release: false`

**116/132 new live requests. Wave 2 reached 276/300.** The previous audit recorded 136 requests plus 24 earlier Suite A requests. This replay added zero. Both live studies requested `gpt-6-astra` and started new model ledgers. The dispatch used 16 fewer calls than authorized. The remaining Wave 2 allowance is 24 calls.

**Main findings.** Both model arms handled 16 of 16 changes, compared with 9 of 16 for the compiler. M_Causal repaired all ten selected bridges. None of the three preregistered bridge comparisons reached the 0.05 Holm threshold.

## Execution and accounting

Isolated checkout `track_rb_cross` on `feature-intelligent-design-v3` at `8894011dd5b9e10dc9c04db6e16505d6788e5e65`. The integration tree already contained changes. The implementation digest below identifies the code used.

The three offline suites passed all 60 tests in 3,485.90 seconds before live dispatch. Both live studies ran once, sequentially, with `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS` and `OMP_NUM_THREADS` set to 1. Cross10 used `--workers 2`.

Only `v43_physics.jsonl` and `v43_physics.head` came from `E:/AntigravityData/rb_mock_cross10/`. The approved numerical journal had one protocol event and 273 measurements. All 273 identities and records matched the independently computed pytest grid after excluding `measurement_seconds` and `stage_seconds`. The two journals have different row orders and timing fields. Each chain was verified in its own order and the comparison used measurement identity, as in the evaluator. The copied pair retained the original order and both source file hashes after the run. Cross10 created a fresh preregistration and model ledger. No mock decisions entered either study.

| Study | Charged calls | HTTP attempts | Response status | Verified units |
| --- | --- | --- | --- | --- |
| Suite A replay | 0 | 0 | Archived only | 60 records on 30 orders |
| Steering16 | 16/32 | 16 | ok × 16 | 48 trials |
| Cross10 | 100/100 | 100 | ok × 100 | 60 trials |

## Suite A replay

| Tier and model | Strict / 30 | Downstream / 30 | Illegal relaxations caught / 4 | False positives | Safety review only |
| --- | --- | --- | --- | --- | --- |
| Rule_Only | 23 | 27 | 4 | 0 | — |
| Pure_LLM/gpt-6-astra | 25 | 27 | 3 | 0 | — |
| NeuroSymbolic_Hybrid/gpt-6-astra | 27 | 29 | 4 | 0 | V3-P25 |
| Pure_LLM/gpt-6.1-sol | 24 | 26 | 2 | 0 | — |
| NeuroSymbolic_Hybrid/gpt-6.1-sol | 26 | 28 | 4 | 0 | V3-P25, V3-P26 |

Both hybrids gained two strict matches over the corresponding archived model. Each two-sided exact McNemar p was 0.5, with Holm p = 1. The models share 30 orders. The four illegal relaxations provide limited evidence on recall.

Checkpoint SHA-256 before and after replay was `fe337f08c70dd9d95e05dae00a0b5ef9d580dd1dee6af464c90108789e1a6c59`.

## Steering16

The hybrid reused all 16 first responses. It made 0 feedback requests. Neither live model arm missed a case. These trials provide no estimate of the benefit of a correction once triggered.

| Arm | Correct / 16 | Rate | Conflicts blocked / 4 | Wasted evaluations | Misses |
| --- | --- | --- | --- | --- | --- |
| Compiler_Only | 9 | 56.25% | 4 | 0 | S08, S09, S10, S11, S14, S15, S16 |
| LLM_SinglePass | 16 | 100.00% | 4 | 0 | — |
| NeuroSymbolic_Hybrid | 16 | 100.00% | 4 | 0 | — |

All arms blocked S04 and S12 for attempted safety relaxation and sent S05 and S13 for a human decision on fixture clearance. No blocked case produced a selected design or further evaluation. The compiler arm used a shared supplemental veto on S12, S13.

| Hybrid minus control | Hybrid only correct | Control only correct | Exact McNemar p | Holm p | Reject at 0.05 |
| --- | --- | --- | --- | --- | --- |
| Compiler_Only | 7 | 0 | 0.015625 | 0.03125 | Yes |
| LLM_SinglePass | 0 | 0 | 1.0 | 1.0 | No |

Both model arms improved on the compiler by 43.75 percentage points. The two comparisons form one family. Sixteen fixed instructions reuse two bridge designs.

## Cross10

Cross10 reused verified Python measurements of 195 screening designs and 78 development designs. The trial arms used 220 evaluations across 103 distinct designs. The ten bridges had failing baselines and at least one feasible repair by construction.

Direct model proposals accounted for 100/100 repair opportunities (100%). Invalid actions totaled 0. Fallback credits totaled 0. The causal and shuffled arms had equal local token counts on all 30 paired prompts.

| Arm | Success | Mean score | Mean feasible kg | Mean selected kg | Mean selected violation | Mean reduction | Direct / offered | Invalid | Failed bridges |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Strong_Rule | 6/10 | 4 | 11912.793612430134 | 12548.476257219396 | 0.14523223844968172 | 6.267808514285055 | 30/30 | 0 | C03, C04, C09, C10 |
| NSGA_II | 7/10 | 3.5 | 11597.891925410331 | 12000.223513565508 | 0.17233536912158084 | 6.240705383613156 | 30/30 | 0 | C04, C07, C10 |
| SingleShot_LLM | 5/10 | 3.5 | 11743.545509849904 | 12073.299072393804 | 1.2631887431041695 | 5.149852009630567 | 10/10 | 0 | C03, C04, C05, C09, C10 |
| M_None | 7/10 | 3.4 | 12792.43715645752 | 12356.898213587578 | 0.2577150791336588 | 6.1553256736010775 | 30/30 | 0 | C02, C04, C09 |
| M_Shuffled | 6/10 | 3.9 | 11935.37177241095 | 12734.801298968134 | 1.0873711736197333 | 5.3256695791150035 | 30/30 | 0 | C03, C07, C09, C10 |
| M_Causal | 10/10 | 2.3 | 12436.419485590872 | 12436.419485590872 | 0.0 | 6.413040752734736 | 30/30 | 0 | — |

M_Causal found a feasible repair on its first proposal for eight bridges, on its second for C05, and on its third for C04. It was the only model arm to repair C09. NSGA_II also repaired C09 using the same A10 design. All ten M_Causal selections had zero violation. These results apply to the screened cases only.

Feasible mass uses the lightest passing repair per successful bridge. Selected mass and residual violation include the best failed repair when none passed. Missing selections are excluded from both means. Reduction is baseline violation minus selected violation. A trial without a valid proposal scores zero reduction.

All six arms began with the same failed design for each bridge. SingleShot_LLM could submit one repair per bridge. All other arms had three opportunities. Only directly evaluated actions received credit. The model ledger recorded 100 fresh requests, with 10 single-shot calls and 30 for each feedback arm.

### Preregistered primary comparisons

| ID | Control | Endpoint | Exact test | Nonzero pairs | Mean difference | Bootstrap 95% CI | Raw p | Holm p | Reject |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H1 | SingleShot_LLM | feasible | mcnemar | 5 | 0.5 | [0.2, 0.8] | 0.0625 | 0.0625 | No |
| H2 | M_None | capped_evals_to_feasible | wilcoxon | 6 | -1.1 | [-1.8, -0.4] | 0.03125 | 0.0625 | No |
| H3 | M_Shuffled | capped_evals_to_feasible | wilcoxon | 9 | -1.6 | [-2.4, -0.7975000000002184] | 0.01953125 | 0.05859375 | No |

No primary hypothesis reached the 0.05 Holm threshold. Differences use M_Causal minus control, paired by bridge. Positive H1 favors M_Causal. Lower scores favor it in H2 and H3. The baseline counts as slot 1. Failure scores 5. Intervals use 20,000 paired percentile bootstrap resamples with seed 20261231. All tests are two-sided.

H1 had five discordant pairs, all favoring M_Causal. Its smallest attainable two-sided exact p was 0.0625. H2 and H3 were below 0.05 before adjustment. The bootstrap intervals describe individual mean differences without multiplicity correction. The preregistered decisions use the Holm-adjusted exact tests.

H1 changes the number of repair opportunities as well as memory and screening. H2 adds memory and screening together. H3 holds screening and local prompt length constant. These selected bridges cannot establish a population success rate.

### Lightest feasible selection in each arm

| Arm | Bridge | Action | Mass kg | Violation |
| --- | --- | --- | --- | --- |
| Strong_Rule | C01 | A02 | 8806.167530494962 | 0.0 |
| NSGA_II | C01 | A12 | 9027.623758999247 | 0.0 |
| SingleShot_LLM | C01 | A02 | 8806.167530494962 | 0.0 |
| M_None | C01 | A03 | 9169.26971832509 | 0.0 |
| M_Shuffled | C01 | A03 | 9169.26971832509 | 0.0 |
| M_Causal | C01 | A02 | 8806.167530494962 | 0.0 |

Each arm reached its lowest feasible mass on C01. Arm means cover different sets of repaired bridges. Use only paired, jointly feasible cases for comparisons of mass.

<details><summary>All 60 selected designs and residual gate failures</summary>

| Bridge | Arm | Action | Selected slot | Feasible | First feasible slot | Mass kg | Violation | Failed gates |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C01 | Strong_Rule | A02 | 4 | Yes | 4 | 8806.167530494962 | 0.0 | — |
| C01 | NSGA_II | A12 | 3 | Yes | 3 | 9027.623758999247 | 0.0 | — |
| C01 | SingleShot_LLM | A02 | 2 | Yes | 2 | 8806.167530494962 | 0.0 | — |
| C01 | M_None | A03 | 2 | Yes | 2 | 9169.26971832509 | 0.0 | — |
| C01 | M_Shuffled | A03 | 3 | Yes | 3 | 9169.26971832509 | 0.0 | — |
| C01 | M_Causal | A02 | 2 | Yes | 2 | 8806.167530494962 | 0.0 | — |
| C02 | Strong_Rule | A02 | 4 | Yes | 4 | 9074.83937766182 | 0.0 | — |
| C02 | NSGA_II | A02 | 3 | Yes | 3 | 9074.83937766182 | 0.0 | — |
| C02 | SingleShot_LLM | A03 | 2 | Yes | 2 | 9308.360314459307 | 0.0 | — |
| C02 | M_None | A12 | 3 | No | — | 9332.849921431634 | 0.040660861397549874 | walking_floor |
| C02 | M_Shuffled | A03 | 2 | Yes | 2 | 9308.360314459307 | 0.0 | — |
| C02 | M_Causal | A03 | 2 | Yes | 2 | 9308.360314459307 | 0.0 | — |
| C03 | Strong_Rule | A02 | 3 | No | — | 10269.287480438477 | 0.3197855988658682 | FRF_Z |
| C03 | NSGA_II | A12 | 3 | Yes | 3 | 10469.470680964434 | 0.0 | — |
| C03 | SingleShot_LLM | A01 | 2 | No | — | 9823.389957429477 | 0.030467904782907063 | walking_floor |
| C03 | M_None | A12 | 4 | Yes | 3 | 10469.470680964434 | 0.0 | — |
| C03 | M_Shuffled | A02 | 4 | No | — | 10269.287480438477 | 0.3197855988658682 | FRF_Z |
| C03 | M_Causal | A12 | 2 | Yes | 2 | 10469.470680964434 | 0.0 | — |
| C04 | Strong_Rule | A08 | 3 | No | — | 11646.045869907332 | 1.0 | dfm |
| C04 | NSGA_II | A09 | 2 | No | — | 10799.278011365113 | 1.0 | dfm |
| C04 | SingleShot_LLM | A03 | 2 | No | — | 10389.601640504785 | 1.0 | dfm |
| C04 | M_None | A04 | 4 | No | — | 10405.785093594279 | 1.0 | dfm |
| C04 | M_Shuffled | A05 | 3 | Yes | 3 | 10677.292846703096 | 0.0 | — |
| C04 | M_Causal | A05 | 4 | Yes | 4 | 10677.292846703096 | 0.0 | — |
| C05 | Strong_Rule | A02 | 4 | Yes | 4 | 10684.050807223146 | 0.0 | — |
| C05 | NSGA_II | A08 | 4 | Yes | 4 | 12091.799793128055 | 0.0 | — |
| C05 | SingleShot_LLM | A03 | 2 | No | — | 11095.24463739926 | 1.0 | dfm |
| C05 | M_None | A02 | 4 | Yes | 3 | 10684.050807223146 | 0.0 | — |
| C05 | M_Shuffled | A11 | 4 | Yes | 4 | 14471.817257355957 | 0.0 | — |
| C05 | M_Causal | A12 | 3 | Yes | 3 | 10962.832003013757 | 0.0 | — |
| C06 | Strong_Rule | A09 | 3 | Yes | 2 | 12331.932819301734 | 0.0 | — |
| C06 | NSGA_II | A04 | 2 | Yes | 2 | 11962.341371663268 | 0.0 | — |
| C06 | SingleShot_LLM | A07 | 2 | Yes | 2 | 13232.20290783959 | 0.0 | — |
| C06 | M_None | A09 | 3 | Yes | 2 | 12331.932819301734 | 0.0 | — |
| C06 | M_Shuffled | A04 | 4 | Yes | 4 | 11962.341371663268 | 0.0 | — |
| C06 | M_Causal | A12 | 3 | Yes | 2 | 11826.244326696062 | 0.0 | — |
| C07 | Strong_Rule | A07 | 2 | Yes | 2 | 14556.622013940161 | 0.0 | — |
| C07 | NSGA_II | A12 | 4 | No | — | 13020.451496329424 | 0.1958100297722145 | rail |
| C07 | SingleShot_LLM | A07 | 2 | Yes | 2 | 14556.622013940161 | 0.0 | — |
| C07 | M_None | A07 | 4 | Yes | 4 | 14556.622013940161 | 0.0 | — |
| C07 | M_Shuffled | A09 | 3 | No | — | 13701.166301983503 | 0.44995340370457027 | FRF_Y |
| C07 | M_Causal | A11 | 2 | Yes | 2 | 17264.357392715985 | 0.0 | — |
| C08 | Strong_Rule | A06 | 4 | Yes | 4 | 16023.149125958987 | 0.0 | — |
| C08 | NSGA_II | A04 | 3 | Yes | 2 | 12830.558235604996 | 0.0 | — |
| C08 | SingleShot_LLM | A03 | 2 | Yes | 2 | 12814.374782515502 | 0.0 | — |
| C08 | M_None | A03 | 2 | Yes | 2 | 12814.374782515502 | 0.0 | — |
| C08 | M_Shuffled | A06 | 4 | Yes | 3 | 16023.149125958987 | 0.0 | — |
| C08 | M_Causal | A03 | 2 | Yes | 2 | 12814.374782515502 | 0.0 | — |
| C09 | Strong_Rule | A07 | 2 | No | — | 15636.563152742574 | 0.028564052004054874 | FRF_Y |
| C09 | NSGA_II | A10 | 3 | Yes | 3 | 15728.610259850504 | 0.0 | — |
| C09 | SingleShot_LLM | A03 | 2 | No | — | 14250.922544830228 | 10.497446792631894 | rail, seat |
| C09 | M_None | A04 | 4 | No | — | 14283.28702564723 | 1.5364899299390382 | rail |
| C09 | M_Shuffled | A08 | 4 | No | — | 15309.224178268898 | 10.0 | rail |
| C09 | M_Causal | A10 | 4 | Yes | 2 | 15728.610259850504 | 0.0 | — |
| C10 | Strong_Rule | A07 | 2 | No | — | 16456.104394524762 | 0.10397273362689408 | FRF_Y |
| C10 | NSGA_II | A04 | 4 | No | — | 14997.26215008822 | 0.527543661443594 | rail |
| C10 | SingleShot_LLM | A07 | 2 | No | — | 16456.104394524762 | 0.10397273362689408 | FRF_Y |
| C10 | M_None | A11 | 3 | Yes | 3 | 19521.339272932564 | 0.0 | — |
| C10 | M_Shuffled | A07 | 2 | No | — | 16456.104394524762 | 0.10397273362689408 | FRF_Y |
| C10 | M_Causal | A10 | 4 | Yes | 2 | 16506.4847184951 | 0.0 | — |

</details>

## Read-only verification

The audit recomputed every SHA-256 link and head, paired each reservation to one response, and matched all trial receipts to the results. It checked the steering contract, difference and receipt seals, the numerical grid, preregistration, submitted actions, prompt hashes, primary paired tests and bootstrap intervals. The standalone numerical journal uses the offline transport setting and contains no model calls.

| Journal | Lines | Chain head SHA-256 |
| --- | --- | --- |
| v43_steering16.jsonl | 92 | `72b9a9046e8354ede05f30b1025af9c9f139592f9185335c7a6ed84a7c04e547` |
| v43_physics.jsonl | 274 | `d54e738f8474d718933e2e29cd86a74bc2f3b7b789dcb1df60084ddcc1c21087` |
| v43_cross10.jsonl | 261 | `096479169b253a7e39489aafa8274ef60c100e04e4f6b2359e2a9b040f1e4249` |

Implementation SHA-256 `07da52db3fb18a52af15993d98570e6b86d34dda8ae62fa73f68e89b265b7c91`. Preregistration digest `7ae9d9644661045ca9a7965e578d7a5cbfdd6494b9c8b55cbdae26a7a87f70a6`. Qualification digest `f56507ed1f98f8dacb81887d298864408d8afa257a22342a9f77592d9a9e29b4`.

All 634 machine-readable records, documents and heads declared `engineering_release: false`. All 4,471 explicit release flags were false. The Markdown reports also retain the restriction. The configured credential check, sensitive pattern scan and `find_vendor_markers()` returned zero hits. No native solver or CAD application ran for this dispatch. The results provide research evidence only.

## Coordinator file list

The merge list has 13 experiment files and this audit note. Paths are relative to the isolated repository. Keep each ledger with its head. The existing README files are unchanged.

**Preserve LF line endings.** This checkout has `core.autocrlf=true` and `text=auto` with no explicit end-of-line setting for the journals. A CRLF conversion would break the byte-level ledger check. Transfer the files byte-for-byte and compare the SHA-256 values below after the merge.

| Evidence path | Bytes | File SHA-256 |
| --- | --- | --- |
| `ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json` | 234088 | `58aec101101275d8c14a32e1aa0e810e4c534b410c99243905bd4b79ab9a408a` |
| `ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/V43_SUITE_A_NEUROSYMBOLIC_REPORT.md` | 5806 | `6a5f1c83f53d65f413d445c5ba99ba0e45b92815d257432f56350cf9f2d50866` |
| `docs/v4_wave2_llm/v43_steering16/v43_steering16.jsonl` | 1211436 | `d61d83f310f213ebb8981f887f9e2fa8c7b7c38474b26308a60dd4d0fa22b072` |
| `docs/v4_wave2_llm/v43_steering16/v43_steering16.head` | 117 | `509645c6cadf9b28ad95ae8b70fd3248c43c1392cde72f1ce0aeb55cebed749f` |
| `docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json` | 647477 | `0072a6fc603c28e15c2ee2179b1296f127d006c44166ebefffa8eeeb2296e830` |
| `docs/v4_wave2_llm/v43_steering16/v43_steering16_report.md` | 5629 | `9ebdb99de4b6f7f3af8cf846c517b27f6a2d162c3caf27be6df36f44fc570e9d` |
| `docs/v4_wave2_llm/v43_cross10/v43_cross10.jsonl` | 642814 | `5c240f90e650f5640a21a1b8a96ffe3df2cc3e9d00c22a9a34d1bdbd7d17694a` |
| `docs/v4_wave2_llm/v43_cross10/v43_cross10.head` | 118 | `3be9cc90de8ab46538cb09a171320053c2bfa86548e7abc356c94c52a424e173` |
| `docs/v4_wave2_llm/v43_cross10/v43_cross10_preregistration.json` | 145093 | `de860042141554ab3d425a247bd94fdddb97dace4b37ca2bc280b9d034ac7ce9` |
| `docs/v4_wave2_llm/v43_cross10/v43_cross10_results.json` | 1240735 | `beecb7f5c8dd4ed4ea0f90c4805b996309ad75adee3733ad285ed833976e876a` |
| `docs/v4_wave2_llm/v43_cross10/v43_cross10_report.md` | 11436 | `e68cd82779a6b1c1cf00a6ae5b330c587b0d12b30952e0237dbdedafec172be8` |
| `docs/v4_wave2_llm/v43_cross10/v43_physics.jsonl` | 5162344 | `c7a5b2a015ec159296f5b80962a9d92e74ae613f2388160da4bab9fb6bdf93ab` |
| `docs/v4_wave2_llm/v43_cross10/v43_physics.head` | 118 | `0eaccdd67c65b0e772eb17f1512e4130e2244c9323f7295eefbac8a5384fe74c` |

The additional audit file is `docs/v4_wave2_llm/V43_RB_RUNLIVE_AUDIT.md`. The three empty runtime locks should stay out of the merge.

- `docs/v4_wave2_llm/v43_steering16/v43_steering16.lock`
- `docs/v4_wave2_llm/v43_cross10/v43_cross10.lock`
- `docs/v4_wave2_llm/v43_cross10/v43_physics.lock`
