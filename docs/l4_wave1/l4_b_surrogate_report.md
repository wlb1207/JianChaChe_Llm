# Wave 1B · Bridge-grouped structural surrogate study

Base revision ab7689bea1c8d5bff0a200677f107174157f8ae9 · **engineering_release: false**

**ModalSpacePIGP had the lowest pooled MAE** on 168 designs from 14 held-out bridges. Its error of 0.38048813 was 15.373% below the runner-up, DirectPIGPModel (0.44960472).

**The combined screening target was missed.** ON used 113 solves and OFF used 140. Screening saved 27 calls (19.286%) against a target of at least 35. Under the five nominal gates, false passes were 0/104 (0.000%) and false rejections were 0/36 (0.000%). Of the 3 automatic passes, 1 failed the broader T3 check. Retain the full reaction and stability checks before engineering review.

OFF took 1469.905 s. With a prepared training bank, ON took 1304.222 s (11.272% saved). Including the 14 calibrations and seed fits, ON took 1651.605 s (12.361% change relative to OFF).

## Out-of-bridge predictions

All six models used the same graphs and test folds. Each outer fit used the other 13 bridges. The inner calibration split those 13 into four disjoint validation groups. Prediction received only pre-solve descriptors and prescribed limits. Observation IDs were reattached after prediction. The records cover 84 outer fits and 336 inner calibration fits. The benchmark took 579.081 s.

| Model | MAE | RMSE | R² | PICP 95 | Passes | False passes / unsafe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RawSpectralPriorModel | 1.6160497 | 2.7675339 | -2.9890788 | 94.524% | 0 | 0/129 (0.000%) |
| DirectPIGPModel | 0.44960472 | 0.76540732 | 0.40471087 | 95.238% | 0 | 0/129 (0.000%) |
| PureGPModel | 0.5149224 | 0.92697324 | 0.36782201 | 94.762% | 0 | 0/129 (0.000%) |
| RidgePolyModel | 0.64821213 | 1.0278049 | 0.17480042 | 96.071% | 0 | 0/129 (0.000%) |
| RandomForestModel | 0.59326566 | 1.1191227 | 0.26271601 | 95.357% | 0 | 0/129 (0.000%) |
| ModalSpacePIGP | 0.38048813 | 0.74138342 | 0.59693202 | 94.762% | 0 | 0/129 (0.000%) |

**None of the six models issued a joint LOBO pass.** The zero pooled false-pass counts therefore provide no evidence about the reliability of automatic acceptance on a new bridge. Online decisions below use a different bank after updates.

Pooled MAE and RMSE use each channel's safety limit to remove units before pooling all errors. Pooled R² is the mean of defined channel R² values. PICP is the fraction of observations inside the nominal 95% predictive interval. A negative R² indicates higher squared error than the corresponding test mean. A zero denominator is shown as n/a. CSV values retain full precision.

The five nominal gates are stress ≤ 250 MPa, max live arm or bay utilization ≤ 1, Z and Y accelerance ≤ 6 mm/s²/N each, and consistent buckling factor ≥ 2.2. For each channel, the false-pass test uses that channel's probability and normalized uncertainty. The pooled gate requires the joint probability and the worst uncertainty. Both require in-domain support. The table reports channel errors in MPa, dimensionless ratios or mm/s²/N.

### Errors in each channel's own units

| Channel | MAE leader | Best MAE | ModalSpacePIGP MAE |
| --- | ---: | ---: | ---: |
| stress_mpa | DirectPIGPModel | 18.196136 | 18.635887 |
| live_deflection_ratio | ModalSpacePIGP | 0.10644228 | 0.10644228 |
| broadband_z_acc | ModalSpacePIGP | 3.0949857 | 3.0949857 |
| broadband_y_acc | ModalSpacePIGP | 1.8699658 | 1.8699658 |
| lambda_cr | ModalSpacePIGP | 1.9667183 | 1.9667183 |

ModalSpacePIGP produced false passes when evaluated one channel at a time. live_deflection_ratio had 2/27 (7.407%) and broadband_y_acc had 2/58 (3.448%).

No DOE observation violated the buckling threshold. Its false-pass rate is unidentifiable in these data, even though prediction error can be measured.

ModalSpacePIGP reduced pooled MAE by 15.373% versus DirectPIGPModel, 26.108% versus PureGPModel, 35.865% versus RandomForestModel.

For buckling, DirectPIGPModel achieved the lowest RMSE (2.99601) and the highest R² (0.82475994).

| Channel | Model | MAE | RMSE | R² | PICP 95 | Passes | False passes / unsafe |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stress_mpa | RawSpectralPriorModel | 64.078031 | 73.466084 | -0.24018216 | 95.833% | 83 | 2/36 (5.556%) |
| stress_mpa | DirectPIGPModel | 18.196136 | 24.236213 | 0.86502876 | 95.833% | 99 | 0/36 (0.000%) |
| stress_mpa | PureGPModel | 19.547032 | 27.151804 | 0.83060169 | 94.048% | 85 | 0/36 (0.000%) |
| stress_mpa | RidgePolyModel | 36.720028 | 44.548029 | 0.54399596 | 99.405% | 32 | 0/36 (0.000%) |
| stress_mpa | RandomForestModel | 39.65286 | 48.388834 | 0.46197555 | 93.452% | 41 | 0/36 (0.000%) |
| stress_mpa | ModalSpacePIGP | 18.635887 | 24.99791 | 0.85641168 | 97.024% | 78 | 0/36 (0.000%) |
| live_deflection_ratio | RawSpectralPriorModel | 0.513449 | 0.67581919 | -7.170185 | 94.048% | 0 | 0/27 (0.000%) |
| live_deflection_ratio | DirectPIGPModel | 0.11825501 | 0.15130608 | 0.590472 | 91.071% | 78 | 4/27 (14.815%) |
| live_deflection_ratio | PureGPModel | 0.12601769 | 0.15984748 | 0.54293031 | 89.286% | 83 | 5/27 (18.519%) |
| live_deflection_ratio | RidgePolyModel | 0.11379346 | 0.14305775 | 0.63390516 | 88.095% | 83 | 5/27 (18.519%) |
| live_deflection_ratio | RandomForestModel | 0.14469033 | 0.18110634 | 0.41327019 | 94.643% | 30 | 2/27 (7.407%) |
| live_deflection_ratio | ModalSpacePIGP | 0.10644228 | 0.14184784 | 0.64007147 | 88.095% | 84 | 2/27 (7.407%) |
| broadband_z_acc | RawSpectralPriorModel | 4.78242 | 5.9040033 | -0.8548272 | 95.238% | 0 | 0/109 (0.000%) |
| broadband_z_acc | DirectPIGPModel | 3.9078981 | 4.6954726 | -0.17319144 | 97.024% | 0 | 0/109 (0.000%) |
| broadband_z_acc | PureGPModel | 3.8659603 | 4.6399276 | -0.14559917 | 97.024% | 0 | 0/109 (0.000%) |
| broadband_z_acc | RidgePolyModel | 4.176781 | 5.0557682 | -0.36014302 | 100.000% | 0 | 0/109 (0.000%) |
| broadband_z_acc | RandomForestModel | 3.6359691 | 4.4439287 | -0.050858974 | 97.619% | 0 | 0/109 (0.000%) |
| broadband_z_acc | ModalSpacePIGP | 3.0949857 | 3.7744432 | 0.24191821 | 98.214% | 4 | 0/109 (0.000%) |
| broadband_y_acc | RawSpectralPriorModel | 6.9211732 | 8.7887937 | -4.4070897 | 92.262% | 0 | 0/58 (0.000%) |
| broadband_y_acc | DirectPIGPModel | 2.8277243 | 3.934277 | -0.083514929 | 98.214% | 0 | 0/58 (0.000%) |
| broadband_y_acc | PureGPModel | 2.8277243 | 3.934277 | -0.083514929 | 98.214% | 0 | 0/58 (0.000%) |
| broadband_y_acc | RidgePolyModel | 3.7732032 | 4.7445388 | -0.57577076 | 99.405% | 0 | 0/58 (0.000%) |
| broadband_y_acc | RandomForestModel | 3.0017422 | 3.8090592 | -0.015641629 | 96.429% | 3 | 1/58 (1.724%) |
| broadband_y_acc | ModalSpacePIGP | 1.8699658 | 2.8160267 | 0.44489061 | 94.643% | 49 | 2/58 (3.448%) |
| lambda_cr | RawSpectralPriorModel | 11.791754 | 12.948124 | -2.2731099 | 95.238% | 0 | 0/0 (n/a) |
| lambda_cr | DirectPIGPModel | 2.0556367 | 2.99601 | 0.82475994 | 94.048% | 112 | 0/0 (n/a) |
| lambda_cr | PureGPModel | 2.7605425 | 3.954536 | 0.69469216 | 95.238% | 65 | 0/0 (n/a) |
| lambda_cr | RidgePolyModel | 3.6418574 | 4.3415195 | 0.63201475 | 93.452% | 106 | 0/0 (n/a) |
| lambda_cr | RandomForestModel | 3.4248309 | 5.0361836 | 0.50483493 | 94.643% | 15 | 0/0 (n/a) |
| lambda_cr | ModalSpacePIGP | 1.9667183 | 3.1897085 | 0.80136815 | 95.833% | 152 | 0/0 (n/a) |

### Fitting and uncertainty

RawSpectralPriorModel leaves the Euler–Timoshenko mean fixed and measures residual RMSE on the training fold. DirectPIGPModel learns five response residuals including the broadband peaks. PureGPModel directly learns the same responses. RidgePolyModel selects regularization on its training data. RandomForestModel uses 64 bootstrap CART trees with randomized feature selection. Every model has the same 21 available input features. The raw analytic prior uses its original physical subset.

The two physics-informed GPs estimate a nonnegative gain and offset per prior output on their own training rows. ModalSpacePIGP fits log frequency and the mean and half-difference of absolute landing coordinates on each axis for 18 modes, plus three log static outputs. Its 93 independent ARD Matérn 5/2 GPs propagate 256 antithetic draws through the complex transfer function using a resonant frequency stencil. Predictions use ordinal modes. Mode crossings and omitted posterior correlations can affect peak and joint probability estimates.

Outer training uses seed 20261228 and up to 35 optimization iterations. The inner approximation uses 128 draws, up to 24 iterations and 32 trees. Each held-out inner residual divided by its predicted standard deviation contributes to a channel scale. The higher 95th percentile divided by 1.96 is clipped to [1, 3.5]. Baselines combine Gaussian marginals by product. The modal model counts joint sample passes. Coverage and false passes must be read together.

## Matched-budget screening and active learning

The stream order follows a seeded hash of pre-solve IDs. For each bridge two designs are reserved only for measuring prediction error. OFF solves the remaining ten designs. ON receives the same ordered prescriptions and independently rebuilds the pre-solve graph. Each abstention triggers a fresh analysis. The arms alternate execution order to reduce warm-up bias. No result crosses arms. Only a converged, zero-clash ON response can update the bank. Every bridge starts again from its own 13-bridge training set and training-only uncertainty calibration.

SAFE_PASS requires joint P_safe ≥ 0.95, maximum normalized σ ≤ 0.30 and nearest standardized training distance ≤ 1.85. A known mass-cap excess vetoes a pass. SAFE_PRUNE requires P_unsafe ≥ 0.99, σ ≤ 0.675 and distance ≤ 2.775. All other candidates receive ABSTAIN_OOD. The σ denominator is the limit for upper bounds and max(predicted mean, 2.2) for buckling. Distances use RMS across varying features. The policy is fixed across all streams.

The study targets at least 25% fewer solver calls, zero unsafe false passes and fewer than 2% of feasible candidates incorrectly rejected. False passes divide by all unsafe candidates. False rejections divide by all feasible candidates. OFF has no automatic triage. The frozen control predicts the identical stream from the seed bank without updates. Its abstentions are implied calls only and do not enter the measured timing comparison.

| Policy and scoring | Pass | Prune | Abstain | False passes / unsafe | False rejects / feasible |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen · five gates | 0 | 13 | 127 | 0/104 (0.000%) | 0/36 (0.000%) |
| Online · five gates | 3 | 24 | 113 | 0/104 (0.000%) | 0/36 (0.000%) |
| Online · full T3 | 3 | 24 | 113 | 1/127 (0.787%) | 0/13 (0.000%) |

### Independent OFF results for every automatic pass

| Design | Predicted P_safe | σ | Five gates | Full T3 | Failed T3 checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| F05-D12 | 0.99609375 | 0.15876491 | Pass | Pass | — |
| F06-D08 | 0.9765625 | 0.1687156 | Pass | Pass | — |
| C01_ASYM_DUCT_26M-D04 | 0.98046875 | 0.16597706 | Pass | Fail | rail, seat |

T3 requires minimum rail reaction of at least 6 kN and strictly positive seat reaction. The five-channel prediction does not include either reaction. The underlying rail utilization has a denominator floor of 0.000001 kN. Its capped value cannot recover the magnitude of a negative reaction.

Updating the model changed 16 decisions relative to the frozen bank. The frozen policy would have requested 127 analyses. Where both arms solved the same graph, the largest relative response difference was 3.1707e-10.

One abstention can have several reasons. High uncertainty and distance describe the pass gate. The prune gate separately requires the more stringent unsafe probability.

| Abstention reason | Decisions |
| --- | ---: |
| predictive_sigma_above_ood_threshold | 103 |
| ambiguous_safety_probability | 97 |

Full T3 is a separate reference verdict. Its checks include the original M2 Ritz estimate, mass, component strength, reactions and overturning. A model of the five nominal responses does not certify these additional requirements.

The warm ON path includes descriptor preparation, prediction, callback verification, posterior updates and per-update probe measurements. Seed fitting added 74.748 s. Using the corresponding inner calibration took 272.636 s. The cold equivalent is 1651.605 s. Both arms exclude building the common DOE, evaluation-only controls and artifact publication. Times are measured on this machine, with one paired run per design. Negative savings mean more time was required.

| Bridge | OFF calls | ON calls | Saved | OFF s | Warm ON s | Warm saved | Cold saved | False pass | False reject |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 140 | 113 | 19.286% | 1469.905 | 1304.222 | 11.272% | -12.361% | 0 | 0 |
| F01 | 10 | 4 | 60.000% | 117.040 | 66.157 | 43.475% | 19.508% | 0 | 0 |
| F02 | 10 | 2 | 80.000% | 121.692 | 48.400 | 60.227% | 37.817% | 0 | 0 |
| F03 | 10 | 9 | 10.000% | 82.170 | 82.921 | -0.914% | -32.637% | 0 | 0 |
| F04 | 10 | 6 | 40.000% | 82.326 | 60.235 | 26.834% | -1.029% | 0 | 0 |
| F05 | 10 | 9 | 10.000% | 100.666 | 95.003 | 5.625% | -17.479% | 0 | 0 |
| F06 | 10 | 9 | 10.000% | 100.261 | 94.569 | 5.677% | -18.488% | 0 | 0 |
| F07 | 10 | 10 | 0.000% | 106.144 | 111.195 | -4.759% | -28.592% | 0 | 0 |
| F08 | 10 | 10 | 0.000% | 100.040 | 107.420 | -7.377% | -30.073% | 0 | 0 |
| F09 | 10 | 10 | 0.000% | 112.623 | 117.474 | -4.308% | -26.400% | 0 | 0 |
| F10 | 10 | 9 | 10.000% | 105.841 | 100.938 | 4.633% | -19.733% | 0 | 0 |
| F11 | 10 | 9 | 10.000% | 119.366 | 114.539 | 4.044% | -16.939% | 0 | 0 |
| F12 | 10 | 10 | 0.000% | 123.809 | 129.120 | -4.290% | -24.570% | 0 | 0 |
| C01_ASYM_DUCT_26M | 10 | 6 | 40.000% | 88.764 | 64.388 | 27.462% | 1.033% | 0 | 0 |
| C02_DEEP_TWIN_OBS_38M | 10 | 10 | 0.000% | 109.163 | 111.865 | -2.475% | -23.801% | 0 | 0 |

### What changed during online updates

Across 113 admissions, mean σ at the newly measured point went from 0.82760342 to 0.19314141. It decreased on 112 updates. Mean held-out probe MAE per update went from 0.29328515 to 0.28004508. It improved on 85 updates and worsened on 28. Giving each bridge equal weight, initial and final probe MAEs were 0.37805213 and 0.27118586.

Probe error ended lower on 14 bridges and higher on 0 bridges. The two probes per stream give limited precision for these individual changes.

The rolling abstention rate uses the last five decisions available at each step, then averages across bridges. The probe pairs remain untouched even when their errors increase. An uncertainty reduction at an admitted design alone cannot establish better generalization.

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Abstention | 85.714% | 82.143% | 83.333% | 83.929% | 85.714% | 82.857% | 82.857% | 82.857% | 78.571% | 75.714% |

| Bridge | Frozen abstentions | ON abstentions | σ before | σ after | Initial probe MAE | Final probe MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F01 | 8 | 4 | 0.85591205 | 0.03304004 | 0.57086768 | 0.46984366 |
| F02 | 4 | 2 | 0.90969032 | 0.13504374 | 0.5566672 | 0.48656882 |
| F03 | 10 | 9 | 0.72489128 | 0.039602598 | 0.51286081 | 0.27329281 |
| F04 | 10 | 6 | 1.0199975 | 0.14213987 | 0.31934612 | 0.27087549 |
| F05 | 10 | 9 | 0.8720808 | 0.27760128 | 0.29972499 | 0.25505582 |
| F06 | 10 | 9 | 0.5000777 | 0.15241967 | 0.21524967 | 0.16821561 |
| F07 | 10 | 10 | 1.0849399 | 0.15091731 | 0.52911314 | 0.20214974 |
| F08 | 10 | 10 | 0.9557531 | 0.28798888 | 0.26949343 | 0.17589007 |
| F09 | 10 | 10 | 0.75084059 | 0.1930497 | 0.38274945 | 0.35205443 |
| F10 | 9 | 9 | 0.62140301 | 0.12553973 | 0.41210836 | 0.18649081 |
| F11 | 9 | 9 | 0.78806196 | 0.34440878 | 0.38919627 | 0.3347501 |
| F12 | 10 | 10 | 1.2408113 | 0.39924874 | 0.35221977 | 0.31673502 |
| C01_ASYM_DUCT_26M | 7 | 6 | 0.5874519 | 0.16754097 | 0.16716711 | 0.11854789 |
| C02_DEEP_TWIN_OBS_38M | 10 | 10 | 0.67493792 | 0.07964522 | 0.31596581 | 0.18613176 |

The strict UnifiedChiefFacade evolution panel accepted 113 events and rejected 0. It counted 81 CALIBRATING, 8 EVOLVED_IN_DOMAIN and 24 ABSTAIN_OOD. The last badge was CALIBRATING. The last event describes one bridge stream. It is not a fleet-level readiness decision.

Post-update σ above 0.30 keeps ABSTAIN_OOD. Otherwise two local admissions and a rolling abstention fraction of at most 0.65 are required for EVOLVED_IN_DOMAIN. The remaining events are CALIBRATING. The event IDs identify measured updates within this study. The WPF panel contract was exercised in Python. No WPF session or persistent causal store was activated.

## Design and solver traceability

The DOE contains 168 distinct M2 design hashes. 39 meet the five gates and 129 fail at least one. T3 accepted 13. There were 107 excluded fabrication, identity, geometry or convergence attempts. All accepted rows passed the T3 geometry flags with both recorded clash volumes equal to zero. The clearance test uses unloaded and displaced bounds. CAD solid intersections were not recomputed.

| Bridge | Graphs | Frames | Zonal web patterns | Stay types | Five gates | Full T3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| F01 | 12 | 3 | 4 | 3 | 0 | 0 |
| F02 | 12 | 3 | 4 | 3 | 0 | 0 |
| F03 | 12 | 3 | 4 | 3 | 1 | 0 |
| F04 | 12 | 3 | 4 | 3 | 1 | 0 |
| F05 | 12 | 3 | 4 | 3 | 5 | 3 |
| F06 | 12 | 3 | 4 | 3 | 5 | 4 |
| F07 | 12 | 3 | 4 | 3 | 0 | 0 |
| F08 | 12 | 3 | 4 | 3 | 6 | 4 |
| F09 | 12 | 3 | 4 | 3 | 2 | 0 |
| F10 | 12 | 3 | 4 | 3 | 9 | 0 |
| F11 | 12 | 3 | 4 | 3 | 2 | 0 |
| F12 | 12 | 3 | 4 | 3 | 1 | 0 |
| C01_ASYM_DUCT_26M | 12 | 3 | 4 | 3 | 3 | 0 |
| C02_DEEP_TWIN_OBS_38M | 12 | 3 | 4 | 3 | 4 | 2 |

Each bridge uses the same crossed frame and web prescription plan. Alternate recipes are tried only after geometric, identity or convergence exclusions. The same stock pattern can appear on several bridges. The two custom envelopes extend the F04 and F06 briefs with different spans, support layouts and obstacles. This is a test of transfer to held-out bridge IDs, with no claim of generalization to unseen material systems or wholly new topology families.

The frame, web and stay counts below use the actual graph. A mixed web triple represents three fabrication zones. The grade counts record presence in a design and can overlap.

The cut lists contain 5 root chord, 4 mid chord, 3 outer chord and 4 leg section sizes. Nominal depths in mm span [1700, 1800, 1850, 1900]. Depth changes in mm span [0.0, 100.0, 180.0, 350.0, 450.0, 550.0]. Seat stiffnesses in kN/mm are [10, 25, 50, 80]. Rail counts are [2, 3, 4].

| Factor | Level | Graphs |
| --- | ---: | ---: |
| framing_mode | fish_belly | 56 |
| framing_mode | haunched_root | 56 |
| framing_mode | uniform | 56 |
| web_topology | k_brace/k_brace/k_brace | 24 |
| web_topology | k_brace/k_brace/x_brace | 6 |
| web_topology | pratt/pratt/pratt | 42 |
| web_topology | warren/warren/warren | 42 |
| web_topology | x_brace/k_brace/k_brace | 12 |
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
| Per-mode maxima, all 18 modes | 630/1008 | 100.911% | F12-D12, Z, 2.0 |
| Both landings, first six modes | 547/1008 | 100.000% | F10-D04, Y, 3.0 |

## Reproduction and limits

The model and decision protocol has SHA-256 c1e7cf4a152b551ad0ed5920c6ed7562084a66e2ddf37968d560158eac991f8e.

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
