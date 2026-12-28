# Deep-Span M3 NLP & Negotiation Standalone Audit (T1-R2 Aligned)

**engineering_release: false**

Standalone offline verification for `IntelligentDesignEngine/deep_span/m3_nlp_nego`, decoupled from `m2_vision`, preserving 100% `ledger.py` backwards compatibility for `m2_core`, and aligned to the finalized `T1-R2` physics contract and explicit multi-objective user preferences.

## 1. Receipt & Decoupling Audit

- Decoupled from `m2_vision`: `True` (7 standalone modules AST-checked)
- `ledger.py` backwards compatibility (`m2_core`): `True`
- Immutable text-LLM SSE receipts verified: `21` (`E:\ANSYS_APDL_Workspace\runs\deep_span_m2_m3_a3_20261225`), model `gpt-6.1-sol`, tokens `11709` (prompt `5684`, completion `6025`), median latency `9.873 s`
- Immutable beam search archives verified: `2` (`B04.beam.json`, `B05.beam.json`)

## 2. Adversarial NLP Contract Compilation

| Stage | Field | Exact Contract | Routing |
|---|---|---|---|
| Raw LLM | 158/160 (98.75%) | 14/16 (87.50%) | 15/16 (93.75%) |
| Compiler Verified | 160/160 (100.00%) | 16/16 (100.00%) | 16/16 (100.00%) |

16 blind cases / 18 calls / 7819 tokens.

## 3. Normative Retrieval & T1-R2 Norm Gates

- Official KB inventory: `272` records / `54` rules (read-only).
- Controlled single-factor pairs (8 pairs / 16 queries): `L1=16/16`, `L2=16/16`, `L3=16/16`, `L4=0` (unfiltered distractor exposure `16/16`, filtered distractor leakage `0/16`).
- T1-R2 normative gate pairs (`T1-DYN-01/02`, `T1-GEO-01`, `T1-IFC-01`): `10/10` PASS.

## 4. Finite-Domain Lock-First Negotiation

| Case | Unit | Before Lock | Locked Cap | Expanded Cap | Pareto Count | Status |
|---|---|---:|---:|---:|---:|---|
| B04_CONFLICT_34M_WHEEL11 | kN | 14.68 | 14.68 | 14.63 | 5 | PENDING_HUMAN_AUTHORIZATION |
| B05_CONFLICT_28M_MASS_Q355 | kg | 8316.20 | 8860.96 | 8502.00 | 7 | PENDING_HUMAN_AUTHORIZATION |

- Fixed-header geometric infeasibility proof: `gap_mm=45.0` (`PROVED_INFEASIBLE_UNDER_STATED_ASSUMPTIONS`), redesign status `PENDING_HUMAN_AUTHORIZATION`.

## 5. T1-R2 Physics Gate & Multi-Objective Preference Alignment

- Evidence source (read-only): `docs/deep_span_m1_physics_evidence.json` (`schema=T1-R2`)
- Strict T1-R2 hard gates (`1.35-3.30 Hz <= 6.0` Z/Y @ 2% damping, `f1_walk_hz` floor, zero-clash `internal_mm3==0.0` & `bridge_mm3==0.0`, `interface_lock==True`):
  - Level-3 vehicles passing: `4/4`
  - Legacy A1 baselines passing: `0/9` (`7` directly violate 2% broadband Z/Y <= 6.0; `4` flagged for walking-floor/frequency-shift softening)
  - F06 clash proof: before blocked (`True`), after passed (`True`)
- Non-mass-only multi-objective preference verification (`6` scenarios):
  - Default balanced winner (mass secondary = 0.05): `M1_L3_FISHBELLY_35_4M` (distinct from lightest Level-3 `M1_L3_F06_ZERO_CLASH`)
  - Explicit lightweight/cost-first winner: `M1_L3_F06_ZERO_CLASH`

| Scenario | Status | Mass Prioritized | Recommended | Auto-Approved | Hard Gates Preserved |
|---|---|---:|---|---:|---:|
| P1_DEFAULT_BALANCED | READY_FOR_RANKING | False | M1_L3_FISHBELLY_35_4M | False | True |
| P2_SAFETY_AND_STIFFNESS_NO_MASS | READY_FOR_RANKING | False | M1_L3_FISHBELLY_35_4M | False | True |
| P3_CLEARANCE_PRIORITY | READY_FOR_RANKING | False | M1_L3_FISHBELLY_35_4M | False | True |
| P4_EXPLICIT_LIGHTWEIGHT_COST | READY_FOR_RANKING | True | M1_L3_F06_ZERO_CLASH | False | True |
| P5_CONFLICTING_CAPS_NEEDS_DECISION | NEEDS_USER_DECISION | False | NONE | False | True |
| P6_HARD_GATE_OVERRIDE_BLOCKED | PENDING_HUMAN_AUTHORIZATION | False | NONE | False | True |

## 6. Offline Verification Command

```
python -B -X utf8 -m IntelligentDesignEngine.deep_span.m3_nlp_nego.run_m3_nlp_verify --offline
```

No ANSYS, OCCT/CadQuery, SolidWorks, or live network calls are invoked in `--offline` mode.
