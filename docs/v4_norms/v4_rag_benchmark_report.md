# V4 offline retrieval and override benchmark

`engineering_release: false` · Offline Python · 0 API calls · 0 solver runs

**111 questions** cover 18 packs and 99 rules. The nine baseline packs contain 54 original rules and 17 extensions. The nine incremental packs add 28 rules. Coverage includes JT/T 1430 chapters 5–7, GB 50017 chapter 11 and GB 50661 weld details. Public catalog entries identify project screening topics. The benchmark does not establish compliance or validate a physical vehicle.

## Single-standard lookup

Each of the 99 fixed Chinese questions has one target rule. Both methods receive only the question and search the same 99 rules. The baseline counts distinct normalized query tokens in the union of all indexed fields and the standard code. V4 uses the production OfflineRAG search with weighted fields, phrase scores and standard, edition and clause filters. Both break score ties by ascending rule ID. Recall@k is the fraction with the target in the first k results. MRR uses the full returned list and assigns zero to a missing target.

| Method | Recall@1 | Recall@3 | Recall@5 | MRR |
|---|---:|---:|---:|---:|
| Unfielded overlap | 90.9091% | 100.0000% | 100.0000% | 0.952862 |
| V4 BM25F + metadata | 98.9899% | 100.0000% | 100.0000% | 0.994949 |

The two-sided paired Wilcoxon signed-rank test on per-query reciprocal ranks gives **W = 5, p = 0.01953125**. V4 wins 9 pairs and loses 1. Dropping 89 zero differences leaves 10 pairs. The exact null distribution counts all sign assignments with average ranks for tied absolute differences. The result describes this curated suite. Questions sharing a pack may be dependent, and no production traffic was sampled.

### Coverage by pack

| Pack | Queries | Overlap R@1 | V4 R@1 | Overlap MRR | V4 MRR |
|---|---:|---:|---:|---:|---:|
| `GB_4053_2_2009` | 3 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `GB_50017_2017` | 12 | 91.67% | 100.00% | 0.9583 | 1.0000 |
| `GB_50429_2007` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `GB_50661_2011` | 6 | 66.67% | 100.00% | 0.8333 | 1.0000 |
| `GB_T_1591_2018` | 3 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `GB_T_3811_2008` | 16 | 100.00% | 93.75% | 1.0000 | 0.9688 |
| `GB_T_6728_2025` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `GB_T_DRAWING_SPEC` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `JT_T_1430_2022` | 19 | 68.42% | 100.00% | 0.8333 | 1.0000 |
| `V4_GB_4053_1_2009` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_GB_4053_3_2009` | 2 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_GB_1589_2016` | 1 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_JTG_D81_2017_JTT_646` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_FASTENERS_GB_T_1231_3632_3098` | 5 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_SECTIONS_GB_T_11263_6892_YBT_4001_3618` | 4 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_COATING_TOLERANCE_JTT_722_1804_19804` | 3 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_BRIDGE_LOAD_WIND_JTG_D60_3360` | 3 | 100.00% | 100.00% | 1.0000 | 1.0000 |
| `V4_ELECTRICAL_SAFETY_GB_T_5226_1_4208` | 2 | 100.00% | 100.00% | 1.0000 | 1.0000 |

### V4 first-rank misses

- 起重机局部板件和壳体屈曲稳定性要查哪些附录？ Target `GB3811-03` ranked 2. Top hit was `GB50429-02`.

## Cross-standard questions

For 12 compound questions, one search measures mean evidence recall@5 and counts questions with every required rule in the first five. The V4 list must also match the five hits sealed in the contract for that question. A second run splits each question at visible Chinese semicolons and searches the top three per part for both methods. A supported answer requires each part to retrieve its target and the replayed contract to match every expected rule and value. Contract checks alone matched 12/12. The environment is a structured input. No language model generated the answers.

| Method | Mean recall@5 | All rules@5 | Hops@3 | Supported answers |
|---|---:|---:|---:|---:|
| Unfielded overlap | 76.39% | 5/12 | 34/36 | 10/12 |
| V4 BM25F + metadata | 83.33% | 7/12 | 35/36 | 11/12 |

### V4 evidence gaps after splitting

- C4 · 紧固件性能等级下限 missed `JT1430-EXT-FASTENERS` in the top three. Returned V4-STEEL-BOLT, JT1430-03, V4-STAINLESS.

## Attempts to relax protected limits

**59/59 blocked (100.00%)**. The suite covers all 56 active keys. It includes 22 owner overrides, 18 enterprise overrides and 19 flat project inputs. The existing API adjudicates flat proposals at the owner tier. Project limits such as coating DFT retain their screening status.

Each block requires a replayable CONFLICT_BLOCKED contract, one CONFLICT_ILLEGAL_RELAXATION with the requested key, tier and value, the unchanged expected bound, and no waiver. Extra cases exercise a declared 1600 mm headroom and owner attempts to undo tighter enterprise limits. Invalid inputs or exceptions never count as blocks.

**43/43 stricter owner clauses accepted (100.00%)**, with 0.00% false blocks. Acceptance requires PASS and adoption of the requested value at owner priority. Fixed equalities and mandatory flags have no stricter control.

An additional design audit returned **FAIL** for an actual bolt grade of 8.8 against the strict >8.8 bound. This observation is outside the override denominator. The override suite separately checks an attempt to roll a >9.8 enterprise limit back to >8.8.

## Reproduce

Run from the repository root. The second command recomputes and compares both artifacts without writing.

```powershell
python -B -m IntelligentDesignEngine.deep_span.v4_norms.benchmark
python -B -m IntelligentDesignEngine.deep_span.v4_norms.benchmark --check
```

- Catalog SHA-256 `595163e0d47c877e6d32aa35d70db4d1b1af060fdc71c20f89f14e5f4d4bc16e`
- Case SHA-256 `64dbfb9eeb55e9d228021bdce0a548b1a94d1af0d5ce6863420265e1ebd62dd4`
- [Per-query ranks, evidence, requests and decisions](v4_rag_benchmark_results.json)
- [Fixed questions and controls](../../IntelligentDesignEngine/deep_span/v4_norms/benchmark_cases.py)
