# F11 diagnostic correction and launch history

engineering_release = false

The earlier 21,000 N imbalance finding is withdrawn. Sorting the JSON case keys changed the order used to pair applied loads with RST records. The regenerated T1 load book reproduced the original APDL bytes. Across 216 ordered sets, the largest residual force component was 0.000913447349 N and the largest moment component was 7.2743734 N mm.

The original launches still fail the zero-warning gate. The rejected binaries are retained on E for comparison only. The initial diagnostic bypassed the log check in memory to inspect a rejected file. All results used for acceptance passed the unchanged T1 log reader.

| Rejected folder | Errors | Warnings | Threads logged | Elapsed, s | Provenance |
|---|---:|---:|---:|---:|---|
| F11_np2_warning | 0 | 219 | 2 | 276.0 | original folder retained under failed_native_runs after relocation |
| F11_retry_np1 | 0 | 219 | 1 | 300.0 | requested one thread, wrapper recorded two in the command |
| F11_retry_np1_receipted | 0 | 219 | 1 | 278.0 | launch record reconstructed after writer exception, exit code unverified |

## Same design in centimetres and decanewtons

The input and result conversions were specified after diagnosis and before the final run. The base mass and time units stay tonnes and seconds. The cut list, connections, graph, STEP, load sequence, solver and physical tolerances are the same. The check uses all static sets, 432 buckling roots, 48 frequencies and walking broadband responses at 2% damping.

| Quantity | Maximum absolute difference | Preset limit |
|---|---:|---:|
| corner_stress_mpa | 9.15527345e-06 | 0.005 |
| frequency_hz | 2.59228427e-08 | 0.0001 |
| mass_kg | 0 | 0.001 |
| modal_response | 2.78647816e-08 | 0.005 |
| reaction_n | 0.00193540797 | 0.05 |
| root_relative | 1.01084256e-07 | 0.0001 |
| rotation_rad | 7.2131936e-10 | 1e-06 |
| translation_mm | 1.07991851e-05 | 0.001 |

Physical graph hash — 5fe0a1b26f95c210029cf55c4185f64edbfd2c7438e032b9f5ab68e864466283
Plan SHA-256 — 12169078344ea70f9d1fbe5315e4ddc3e10652f981c7d2c5187eb15b8a765737
Comparison SHA-256 — 282fa65fe317590d86948730fc259cf468f7f9069b2cd2dfb860b90d920e0e1d
Final combined native pass — True
Prior snapshot retained at E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227\evidence.json
Historical diagnosis retained at E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227\native_failure_F11.json
