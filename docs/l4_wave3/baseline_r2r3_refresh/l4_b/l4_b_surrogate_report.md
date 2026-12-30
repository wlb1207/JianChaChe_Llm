# Wave 1B · Bridge-grouped structural surrogate study

Base revision ab7689bea1c8d5bff0a200677f107174157f8ae9 · **engineering_release: false**

**ModalSpacePIGP had the lowest pooled MAE** on 168 designs from 14 held-out bridges. Its error of 0.40773071 was 14.107% below the runner-up, DirectPIGPModel (0.47469494).

**The combined screening target was met.** ON used 101 solves and OFF used 140. Screening saved 39 calls (27.857%) against a target of at least 35. Under the eight nominal gates, false passes were 0/114 (0.000%) and false rejections were 0/26 (0.000%). Of the 2 automatic passes, 1 failed the broader T3 check. Retain the full reaction and stability checks before engineering review.

OFF took 1338.245 s. With a prepared training bank, ON took 1146.503 s (14.328% saved). Including the 14 calibrations and seed fits, ON took 1486.296 s (11.063% change relative to OFF).

## Out-of-bridge predictions

All six models used the same graphs and test folds. Each outer fit used the other 13 bridges. The inner calibration split those 13 into four disjoint validation groups. Prediction received only pre-solve descriptors and prescribed limits. Observation IDs were reattached after prediction. The records cover 84 outer fits and 336 inner calibration fits. The benchmark took 493.800 s.

| Model | MAE | RMSE | R² | PICP 95 | Passes | False passes / unsafe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RawSpectralPriorModel | 1.6683173 | 3.0207959 | -4.2790166 | 94.524% | 0 | 0/136 (0.000%) |
| DirectPIGPModel | 0.47469494 | 0.90449433 | 0.53071282 | 93.810% | 0 | 0/136 (0.000%) |
| PureGPModel | 0.57843141 | 1.1112804 | 0.48497801 | 93.571% | 0 | 0/136 (0.000%) |
| RidgePolyModel | 0.76173735 | 1.4403165 | 0.21505286 | 91.310% | 0 | 0/136 (0.000%) |
| RandomForestModel | 0.6045273 | 1.3054556 | 0.47183157 | 96.071% | 0 | 0/136 (0.000%) |
| ModalSpacePIGP | 0.40773071 | 0.77211731 | 0.59457009 | 91.548% | 0 | 0/136 (0.000%) |

**None of the six models issued a joint LOBO pass.** The zero pooled false-pass counts therefore provide no evidence about the reliability of automatic acceptance on a new bridge. Online decisions below use a different bank after updates.

Pooled error comparisons cover the five shared outputs. Only ModalSpacePIGP predicts the three additional gates. They require minimum rail reaction ≥ 6 kN, minimum seat reaction > 0 kN and min(k_nom/1.50, k_105/1.50, k_park/1.25) ≥ 1. An unobserved gate forces abstention. Five-output comparators cannot grant a pass.

Pooled MAE and RMSE use each channel's safety limit to remove units before pooling all errors. Pooled R² is the mean of defined channel R² values. PICP is the fraction of observations inside the nominal 95% predictive interval. A negative R² indicates higher squared error than the corresponding test mean. A zero denominator is shown as n/a. CSV values retain full precision.

The five shared gates are stress ≤ 250 MPa, max live arm or bay utilization ≤ 1, Z and Y accelerance ≤ 6 mm/s²/N each, and consistent buckling factor ≥ 2.2. For each channel, the false-pass test uses that channel's probability and normalized uncertainty. The pooled gate requires the joint probability and the worst uncertainty. Both require in-domain support. The table reports channel errors in MPa, dimensionless ratios or mm/s²/N.

### Errors in each channel's own units

| Channel | MAE leader | Best MAE | ModalSpacePIGP MAE |
| --- | ---: | ---: | ---: |
| stress_mpa | ModalSpacePIGP | 14.177064 | 14.177064 |
| live_deflection_ratio | DirectPIGPModel | 0.083416571 | 0.08406648 |
| broadband_z_acc | RandomForestModel | 1.9676929 | 2.5178994 |
| broadband_y_acc | ModalSpacePIGP | 1.2931822 | 1.2931822 |
| lambda_cr | ModalSpacePIGP | 2.7779368 | 2.7779368 |

ModalSpacePIGP produced false passes when evaluated one channel at a time. broadband_y_acc had 1/38 (2.632%) and min_rail_kn had 5/39 (12.821%).

No DOE observation violated the buckling threshold. Its false-pass rate is unidentifiable in these data, even though prediction error can be measured.

ModalSpacePIGP reduced pooled MAE by 14.107% versus DirectPIGPModel, 29.511% versus PureGPModel, 32.554% versus RandomForestModel.

For buckling, ModalSpacePIGP achieved the lowest RMSE (3.5116484) and the highest R² (0.79472724).

| Channel | Model | MAE | RMSE | R² | PICP 95 | Passes | False passes / unsafe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stress_mpa | RawSpectralPriorModel | 42.004753 | 52.328359 | 0.30436202 | 95.238% | 107 | 2/14 (14.286%) |
| stress_mpa | DirectPIGPModel | 16.603545 | 21.916198 | 0.87797762 | 96.429% | 130 | 0/14 (0.000%) |
| stress_mpa | PureGPModel | 20.377637 | 25.367746 | 0.83651692 | 91.667% | 122 | 0/14 (0.000%) |
| stress_mpa | RidgePolyModel | 28.895948 | 35.357264 | 0.68241034 | 98.214% | 106 | 0/14 (0.000%) |
| stress_mpa | RandomForestModel | 24.779882 | 31.025 | 0.75546973 | 98.214% | 125 | 0/14 (0.000%) |
| stress_mpa | ModalSpacePIGP | 14.177064 | 18.746258 | 0.91072328 | 98.214% | 117 | 0/14 (0.000%) |
| live_deflection_ratio | RawSpectralPriorModel | 0.60134386 | 0.85449484 | -11.792818 | 94.048% | 0 | 0/23 (0.000%) |
| live_deflection_ratio | DirectPIGPModel | 0.083416571 | 0.1163254 | 0.76291917 | 89.881% | 94 | 0/23 (0.000%) |
| live_deflection_ratio | PureGPModel | 0.086772753 | 0.11860538 | 0.75353452 | 89.286% | 95 | 0/23 (0.000%) |
| live_deflection_ratio | RidgePolyModel | 0.11779242 | 0.13966568 | 0.65823564 | 89.286% | 99 | 1/23 (4.348%) |
| live_deflection_ratio | RandomForestModel | 0.11838784 | 0.15893799 | 0.55740882 | 94.643% | 60 | 1/23 (4.348%) |
| live_deflection_ratio | ModalSpacePIGP | 0.08406648 | 0.11179436 | 0.78102872 | 89.881% | 95 | 0/23 (0.000%) |
| broadband_z_acc | RawSpectralPriorModel | 3.3827504 | 4.2341298 | -0.85173035 | 95.833% | 0 | 0/94 (0.000%) |
| broadband_z_acc | DirectPIGPModel | 2.4371796 | 2.9652565 | 0.091815831 | 93.452% | 0 | 0/94 (0.000%) |
| broadband_z_acc | PureGPModel | 2.4975745 | 2.9370553 | 0.10900829 | 96.429% | 0 | 0/94 (0.000%) |
| broadband_z_acc | RidgePolyModel | 3.6031424 | 4.3587657 | -0.96234993 | 95.833% | 0 | 0/94 (0.000%) |
| broadband_z_acc | RandomForestModel | 1.9676929 | 2.4218267 | 0.39419126 | 98.810% | 0 | 0/94 (0.000%) |
| broadband_z_acc | ModalSpacePIGP | 2.5178994 | 3.1849308 | -0.047730083 | 95.238% | 0 | 0/94 (0.000%) |
| broadband_y_acc | RawSpectralPriorModel | 6.6929976 | 8.8733526 | -6.6576517 | 94.048% | 0 | 0/38 (0.000%) |
| broadband_y_acc | DirectPIGPModel | 1.8073374 | 2.848492 | 0.21086714 | 96.429% | 9 | 2/38 (5.263%) |
| broadband_y_acc | PureGPModel | 1.8571793 | 2.8979186 | 0.18324371 | 95.833% | 11 | 2/38 (5.263%) |
| broadband_y_acc | RidgePolyModel | 1.7282746 | 2.3236782 | 0.47486365 | 99.405% | 0 | 0/38 (0.000%) |
| broadband_y_acc | RandomForestModel | 1.7885902 | 2.6708295 | 0.30623489 | 95.833% | 46 | 3/38 (7.895%) |
| broadband_y_acc | ModalSpacePIGP | 1.2931822 | 2.1886972 | 0.53410129 | 82.143% | 109 | 1/38 (2.632%) |
| lambda_cr | RawSpectralPriorModel | 12.964451 | 14.285938 | -2.3972445 | 93.452% | 0 | 0/0 (n/a) |
| lambda_cr | DirectPIGPModel | 3.3356938 | 4.1740349 | 0.70998436 | 92.857% | 86 | 0/0 (n/a) |
| lambda_cr | PureGPModel | 4.3957792 | 5.2420337 | 0.5425866 | 94.643% | 52 | 0/0 (n/a) |
| lambda_cr | RidgePolyModel | 5.9108303 | 6.8360615 | 0.22210461 | 73.810% | 47 | 0/0 (n/a) |
| lambda_cr | RandomForestModel | 4.7939803 | 6.2687794 | 0.34585317 | 92.857% | 12 | 0/0 (n/a) |
| lambda_cr | ModalSpacePIGP | 2.7779368 | 3.5116484 | 0.79472724 | 92.262% | 141 | 0/0 (n/a) |
| min_rail_kn | ModalSpacePIGP | 5.0067844 | 6.9223927 | 0.88249751 | 89.881% | 90 | 5/39 (12.821%) |
| min_seat_kn | ModalSpacePIGP | 2.3191941 | 3.2570858 | 0.88618818 | 89.881% | 92 | 0/23 (0.000%) |
| min_overturning_margin | ModalSpacePIGP | 0.16530687 | 0.23857371 | 0.97260789 | 92.857% | 122 | 0/12 (0.000%) |

### Fitting and uncertainty

RawSpectralPriorModel leaves the Euler–Timoshenko mean fixed and measures residual RMSE on the training fold. DirectPIGPModel learns five response residuals including the broadband peaks. PureGPModel directly learns the same responses. RidgePolyModel selects regularization on its training data. RandomForestModel uses 64 bootstrap CART trees with randomized feature selection. Every model has the same 21 available input features. The raw analytic prior uses its original physical subset.

The two physics-informed GPs estimate a nonnegative gain and offset per prior output on their own training rows. ModalSpacePIGP fits log frequency and the mean and half-difference of absolute landing coordinates on each axis for 18 modes, plus three log static outputs. Its 96 independent ARD Matérn 5/2 GPs propagate 256 antithetic draws through the complex transfer function using a resonant frequency stencil. Predictions use training-only MAC pairing. Mode crossings and omitted posterior correlations can affect peak and joint probability estimates.

Outer training uses seed 20261228 and up to 35 optimization iterations. The inner approximation uses 128 draws, up to 24 iterations and 32 trees. Each held-out inner residual divided by its predicted standard deviation contributes to a channel scale. The higher 95th percentile divided by 1.96 is clipped to [1, 3.5]. Baselines combine Gaussian marginals by product. The modal model counts joint sample passes. Coverage and false passes must be read together.

## Matched-budget screening and active learning

The stream order follows a seeded hash of pre-solve IDs. For each bridge two designs are reserved only for measuring prediction error. OFF solves the remaining ten designs. ON receives the same ordered prescriptions and independently rebuilds the pre-solve graph. Each abstention triggers a fresh analysis. The arms alternate execution order to reduce warm-up bias. No result crosses arms. Only a converged, zero-clash ON response can update the bank. Every bridge starts again from its own 13-bridge training set and training-only uncertainty calibration.

SAFE_PASS requires joint P_safe ≥ 0.95, maximum normalized σ ≤ 0.30 and nearest standardized training distance ≤ 1.85. A known mass-cap excess vetoes a pass. SAFE_PRUNE requires P_unsafe ≥ 0.99, σ ≤ 0.675 and distance ≤ 2.775. All other candidates receive ABSTAIN_OOD. The σ denominator is the limit for upper bounds and max(predicted mean, 2.2) for buckling. Distances use RMS across varying features. The policy is fixed across all streams.

The study targets at least 25% fewer solver calls, zero unsafe false passes and fewer than 2% of feasible candidates incorrectly rejected. False passes divide by all unsafe candidates. False rejections divide by all feasible candidates. OFF has no automatic triage. The frozen control predicts the identical stream from the seed bank without updates. Its abstentions are implied calls only and do not enter the measured timing comparison.

| Policy and scoring | Pass | Prune | Abstain | False passes / unsafe | False rejects / feasible |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen · eight gates | 0 | 8 | 132 | 0/114 (0.000%) | 1/26 (3.846%) |
| Online · eight gates | 2 | 37 | 101 | 0/114 (0.000%) | 0/26 (0.000%) |
| Online · full T3 | 2 | 37 | 101 | 1/126 (0.794%) | 0/14 (0.000%) |

### Independent OFF results for every automatic pass

| Design | Predicted P_safe | σ | Eight gates | Full T3 | Failed T3 checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| F05-D04 | 1 | 0.12518294 | Pass | Pass | — |
| F08-D05 | 0.98046875 | 0.22537541 | Pass | Fail | buckling |

Updating the model changed 35 decisions relative to the frozen bank. The frozen policy would have requested 132 analyses. Where both arms solved the same graph, the largest relative response difference was 6.4838e-11.

One abstention can have several reasons. High uncertainty and distance describe the pass gate. The prune gate separately requires the more stringent unsafe probability.

| Abstention reason | Decisions |
| --- | ---: |
| predictive_sigma_above_ood_threshold | 84 |
| ambiguous_safety_probability | 79 |

Full T3 is a separate reference verdict. Its checks include the original M2 Ritz estimate, mass, component strength, reactions and overturning. A model of the eight nominal responses does not certify these additional requirements.

The warm ON path includes descriptor preparation, prediction, callback verification, posterior updates and per-update probe measurements. Seed fitting added 99.851 s. Using the corresponding inner calibration took 239.943 s. The cold equivalent is 1486.296 s. Both arms exclude building the common DOE, evaluation-only controls and artifact publication. Times are measured on this machine, with one paired run per design. Negative savings mean more time was required.

| Bridge | OFF calls | ON calls | Saved | OFF s | Warm ON s | Warm saved | Cold saved | False pass | False reject |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 140 | 101 | 27.857% | 1338.245 | 1146.503 | 14.328% | -11.063% | 0 | 0 |
| F01 | 10 | 4 | 60.000% | 68.172 | 44.333 | 34.969% | 2.189% | 0 | 0 |
| F02 | 10 | 8 | 20.000% | 73.854 | 67.684 | 8.353% | -24.074% | 0 | 0 |
| F03 | 10 | 4 | 60.000% | 69.917 | 44.499 | 36.354% | -1.540% | 0 | 0 |
| F04 | 10 | 5 | 50.000% | 84.346 | 58.438 | 30.717% | 0.439% | 0 | 0 |
| F05 | 10 | 7 | 30.000% | 82.045 | 70.147 | 14.502% | -15.097% | 0 | 0 |
| F06 | 10 | 9 | 10.000% | 93.701 | 89.770 | 4.195% | -20.434% | 0 | 0 |
| F07 | 10 | 6 | 40.000% | 97.429 | 73.496 | 24.565% | 0.536% | 0 | 0 |
| F08 | 10 | 9 | 10.000% | 95.526 | 92.877 | 2.773% | -22.023% | 0 | 0 |
| F09 | 10 | 9 | 10.000% | 107.484 | 104.862 | 2.439% | -19.978% | 0 | 0 |
| F10 | 10 | 10 | 0.000% | 101.049 | 105.894 | -4.795% | -28.481% | 0 | 0 |
| F11 | 10 | 7 | 30.000% | 116.585 | 95.779 | 17.847% | -2.478% | 0 | 0 |
| F12 | 10 | 8 | 20.000% | 125.583 | 110.572 | 11.952% | -7.012% | 0 | 0 |
| C01_ASYM_DUCT_26M | 10 | 7 | 30.000% | 112.122 | 88.733 | 20.860% | -2.231% | 0 | 0 |
| C02_DEEP_TWIN_OBS_38M | 10 | 8 | 20.000% | 110.432 | 99.418 | 9.973% | -13.183% | 0 | 0 |

### What changed during online updates

Across 101 admissions, mean σ at the newly measured point went from 0.6921784 to 0.12562165. It decreased on 101 updates. Mean held-out probe MAE per update went from 0.37086281 to 0.31307092. It improved on 66 updates and worsened on 35. Giving each bridge equal weight, initial and final probe MAEs were 0.64989325 and 0.23296607.

Probe error ended lower on 12 bridges and higher on 2 bridges. The two probes per stream give limited precision for these individual changes.

The rolling abstention rate uses the last five decisions available at each step, then averages across bridges. The probe pairs remain untouched even when their errors increase. An uncertainty reduction at an admitted design alone cannot establish better generalization.

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Abstention | 100.000% | 89.286% | 85.714% | 82.143% | 81.429% | 74.286% | 75.714% | 68.571% | 67.143% | 62.857% |

| Bridge | Frozen abstentions | ON abstentions | σ before | σ after | Initial probe MAE | Final probe MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F01 | 8 | 4 | 0.4438644 | 0.17577368 | 0.63905166 | 0.15722514 |
| F02 | 8 | 8 | 0.21431943 | 0.10365308 | 0.83033054 | 0.36293852 |
| F03 | 10 | 4 | 0.59685799 | 0.14346186 | 0.78768817 | 0.099503321 |
| F04 | 10 | 5 | 0.41938252 | 0.13297457 | 0.58929407 | 0.22127361 |
| F05 | 6 | 7 | 0.50202027 | 0.12226253 | 0.60649626 | 0.19568129 |
| F06 | 10 | 9 | 0.40669917 | 0.078723709 | 0.22552445 | 0.29962698 |
| F07 | 10 | 6 | 0.44600402 | 0.14365879 | 0.33184041 | 0.21604058 |
| F08 | 10 | 9 | 0.50329284 | 0.10665356 | 1.281241 | 0.18553278 |
| F09 | 10 | 9 | 1.0051271 | 0.17636507 | 1.4297533 | 0.20696617 |
| F10 | 10 | 10 | 0.80086403 | 0.13482097 | 0.4108566 | 0.19575627 |
| F11 | 10 | 7 | 0.8711928 | 0.16931215 | 0.27645962 | 0.095859102 |
| F12 | 10 | 8 | 1.2587076 | 0.12508682 | 0.37311571 | 0.21966923 |
| C01_ASYM_DUCT_26M | 10 | 7 | 0.91539326 | 0.087126949 | 0.874391 | 0.31427117 |
| C02_DEEP_TWIN_OBS_38M | 10 | 8 | 0.99062736 | 0.099912206 | 0.44246274 | 0.49118076 |

The strict UnifiedChiefFacade evolution panel accepted 101 events and rejected 0. It counted 90 CALIBRATING, 9 EVOLVED_IN_DOMAIN and 2 ABSTAIN_OOD. The last badge was CALIBRATING. The last event describes one bridge stream. It is not a fleet-level readiness decision.

Post-update σ above 0.30 keeps ABSTAIN_OOD. Otherwise two local admissions and a rolling abstention fraction of at most 0.65 are required for EVOLVED_IN_DOMAIN. The remaining events are CALIBRATING. The event IDs identify measured updates within this study. The WPF panel contract was exercised in Python. No WPF session or persistent causal store was activated.

## Design and solver traceability

The DOE contains 168 distinct M2 design hashes. 32 meet the eight gates and 136 fail at least one. T3 accepted 18. There were 0 excluded fabrication, identity, geometry or convergence attempts. All accepted rows passed the T3 geometry flags with both recorded clash volumes equal to zero. The clearance test uses unloaded and displaced bounds. CAD solid intersections were not recomputed.

| Bridge | Graphs | Frames | Zonal web patterns | Stay types | Five gates | Full T3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F01 | 12 | 3 | 4 | 3 | 0 | 0 |
| F02 | 12 | 3 | 4 | 3 | 1 | 1 |
| F03 | 12 | 3 | 4 | 3 | 0 | 0 |
| F04 | 12 | 3 | 4 | 3 | 0 | 0 |
| F05 | 12 | 3 | 4 | 3 | 5 | 4 |
| F06 | 12 | 3 | 4 | 3 | 4 | 2 |
| F07 | 12 | 3 | 4 | 3 | 3 | 2 |
| F08 | 12 | 3 | 4 | 3 | 11 | 7 |
| F09 | 12 | 3 | 4 | 3 | 1 | 1 |
| F10 | 12 | 3 | 4 | 3 | 1 | 0 |
| F11 | 12 | 3 | 4 | 3 | 4 | 1 |
| F12 | 12 | 3 | 4 | 3 | 1 | 0 |
| C01_ASYM_DUCT_26M | 12 | 3 | 4 | 3 | 0 | 0 |
| C02_DEEP_TWIN_OBS_38M | 12 | 3 | 4 | 3 | 1 | 0 |

Each bridge uses the same crossed frame and web prescription plan. Alternate recipes are tried only after geometric, identity or convergence exclusions. The same stock pattern can appear on several bridges. The two custom envelopes extend the F04 and F06 briefs with different spans, support layouts and obstacles. This is a test of transfer to held-out bridge IDs, with no claim of generalization to unseen material systems or wholly new topology families.

The frame, web and stay counts below use the actual graph. A mixed web triple represents three fabrication zones. The grade counts record presence in a design and can overlap.

The cut lists contain 5 root chord, 4 mid chord, 3 outer chord and 4 leg section sizes. Nominal depths in mm span [1700, 1800, 1850, 1900]. Depth changes in mm span [0.0, 180.0, 350.0, 450.0, 550.0]. Seat stiffnesses in kN/mm are [10, 25, 50, 80]. Rail counts are [2, 3, 4].

| Factor | Level | Graphs |
| --- | ---: | ---: |
| framing_mode | fish_belly | 56 |
| framing_mode | haunched_root | 56 |
| framing_mode | uniform | 56 |
| web_topology | k_brace/k_brace/k_brace | 42 |
| web_topology | pratt/pratt/pratt | 42 |
| web_topology | warren/warren/warren | 42 |
| web_topology | x_brace/x_brace/x_brace | 42 |
| portal_stays | none | 56 |
| portal_stays | spatial_xz | 56 |
| portal_stays | transverse_x | 56 |
| grade | 6082-T6 | 84 |
| grade | Q355B | 168 |
| grade | Q460C | 84 |

Span/depth uses the horizontal-run-weighted separation of shop chord centrelines. The depth profile factor divides that separation by nominal depth. Chord/web inertia uses the ratio of length-weighted means of (Iy + Iz)/2. Stay/leg stiffness sums member axial stiffnesses after combining subdivisions in series. Mass is divided by 0.4 kg/mm times span. The volume-weighted modulus is divided by Q355B modulus. Rigid offsets give zero splice rotational compliance in this mesh. Additional features cover rail spacing and count, overhang, asymmetry, loads, seat flexibility, lateral bracing, webs, legs and chords.

Each observation carries a compressed physical design, graph and load hashes, actual modal coordinates, response channels and the minimum among 24 signed full-DOF geometric-stiffness pencils. This totals 4032 evaluated states in the DOE. The state shortlist uses Ritz and compression information. Other load states could govern. The three separate native comparisons in [Wave 1A](l4_a_physics_report.md) do not validate every DOE graph. The load_books_xz_b64 entries preserve the exact encoded nodal forces, moments, metadata and settlement keyed by observation ID. Offline replay rehashes each decompressed book.

Real records pass strict ingestion with prior fallback disabled. For transfer verification, the platform average preserves each mass-normalized mode and landing. At drive frequency f, each modal residue p² multiplies −f²/(fₖ² − f² + 2iζffₖ). The common angular-frequency factor cancels. Sum complex contributions independently for each landing, then take the maximum magnitude across the two landings and the 7,801 grid points plus in-band eigenfrequencies. A per-mode envelope can combine incompatible landing coordinates. Exact replay retains both signed sides for all 18 modes, including out-of-band tails.

Across 1008 axis/damping checks over 1.35–3.30 Hz, the largest relative difference was 0.

| Damping | Maximum relative error Z | Maximum relative error Y |
| --- | ---: | ---: |
| 1.0% | 0 | 0 |
| 2.0% | 0 | 0 |
| 3.0% | 0 | 0 |

Two controls isolate the effect of losing landing information or truncating modes. They use the same reference frequency grid for every observation and damping. Only the complete two-landing representation supplies the paired modal training data.

| Coordinate control | Errors > 1% | Worst relative error | Design, axis, damping % |
| --- | ---: | ---: | ---: |
| Per-mode maxima, all 18 modes | 402/1008 | 90.665% | F12-D04, Y, 3.0 |
| Both landings, first six modes | 286/1008 | 47.029% | F10-D02, Y, 3.0 |

## Reproduction and limits

The model and decision protocol has SHA-256 6bc99dbb39f64e375ad2dfe1b57957af8f71c7fc2881e7c38fc1cc20174d52f4.

Python 3.12.0, NumPy 2.5.5, SciPy 1.18.1. The single-process campaign uses in-memory beam FEA. It launches no external native solver, CAD application or live language model. Research triage never grants engineering release.

From the project root set $py to the project Python executable. Offline replay checks source and artifact digests, design identities, the complex transfer, group splits, prior coefficients, calibration scales, saved predictions, all metrics, callback receipts, update events and strict panel ingestion. It cannot independently remeasure elapsed time or prove optimizer convergence. The --run mode regenerates the study.

~~~powershell
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.l4_surrogate.run_l4_surrogate_verify --offline
& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.l4_surrogate.run_l4_surrogate_verify --run
~~~

- [l4_b_doe_observations.json](l4_b_doe_observations.json)
- [l4_b_lobo_benchmark.csv](l4_b_lobo_benchmark.csv)
- [l4_b_screening_ablation.csv](l4_b_screening_ablation.csv)
- [l4_b_evolution_events.json](l4_b_evolution_events.json)
- [l4_b_surrogate_evidence.json](l4_b_surrogate_evidence.json)
