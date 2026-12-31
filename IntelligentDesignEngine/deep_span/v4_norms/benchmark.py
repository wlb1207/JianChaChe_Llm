"""Reproducible offline retrieval and adjudication evaluation for the sealed V4 index."""

from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import groupby
import json
from statistics import mean

from IntelligentDesignEngine import ROOT
from IntelligentDesignEngine.normative_hierarchy import ILLEGAL

from .audit import audit_design_against_contract
from .benchmark_cases import LOOKUPS, MULTI_HOP, PROBES
from .contract import _replay, adjudicate_normative_contract
from .rag import OfflineRAG, _fields, _normalize, _tokens
from .registry import CATALOG_SHA256, find_vendor_markers, load_registry, require

DOCS = ROOT / "docs/v4_norms"
BASELINE = "keyword_overlap"
V4 = "v4_bm25f"


def _overlap_ranker(registry):
    """Same normalized fields and vocabulary, pooled without weights or metadata filters."""
    titles = {s["code"]: s["title"] for p in registry.catalog["standard_packs"]
              for s in (p, *p.get("standards", ()))}
    documents = {}
    for rule in registry.rules:
        code = rule["standard_code"]
        fields = _fields(rule, titles[code])
        documents[rule["id"]] = set(_tokens(" ".join((_normalize(code), *fields))))

    def rank(query):
        terms = set(_tokens(_normalize(query)))
        scores = [(len(terms & words), rid) for rid, words in documents.items()]
        return [rid for score, rid in sorted(scores, key=lambda item: (-item[0], item[1])) if score]

    return rank


def _reciprocal(rank):
    return Fraction(1, rank) if rank else Fraction(0)


def _wilcoxon(differences):
    """Exact two-sided paired signed-rank test. Drop zeros, midrank ties, count sign flips.

    Reciprocal ranks are rational, so ties need no floating-point tolerance. Double
    ranks make every subset sum an integer even for ties of even multiplicity.
    """
    pairs = sorted((abs(d), d > 0) for d in differences if d)
    weights = []
    positive = 0
    for _, tied in groupby(pairs, key=lambda pair: pair[0]):
        signs = [sign for _, sign in tied]
        rank2 = 2 * len(weights) + len(signs) + 1
        positive += rank2 * sum(signs)
        weights.extend([rank2] * len(signs))
    statistic = min(positive, sum(weights) - positive)
    counts = [1] + [0] * statistic
    for weight in weights:
        for total in range(statistic, weight - 1, -1):
            counts[total] += counts[total - weight]
    p = min(1.0, 2 * sum(counts) / (1 << len(pairs)))
    return {"statistic": statistic / 2, "p_value": p, "alternative": "two-sided",
            "method": "exact sign flips with midranks, zero differences dropped",
            "wins": sum(d > 0 for d in differences), "losses": sum(d < 0 for d in differences),
            "ties": len(differences) - len(pairs), "nonzero_pairs": len(pairs)}


def _scores(rows, name):
    ranks = [row[name]["rank"] for row in rows]
    return {**{f"recall_at_{k}": sum(r is not None and r <= k for r in ranks) / len(rows)
               for k in (1, 3, 5)},
            "mrr": float(mean(_reciprocal(r) for r in ranks))}


def _lookups(registry, rankers):
    require(set(LOOKUPS) == set(registry.by_id) and len(set(LOOKUPS.values())) == 99,
            "lookup coverage must be one distinct question per rule")
    rows = []
    for rid, query in LOOKUPS.items():
        rule = registry.get(rid)
        row = {"query": query, "gold_rule_id": rid, "pack_id": rule["pack_id"],
               "standard_code": rule["standard_code"], "clause_ref": rule["clause"]}
        for name, rank in rankers.items():
            hits = rank(query)
            row[name] = {"rank": hits.index(rid) + 1 if rid in hits else None, "top_5": hits[:5]}
        rows.append(row)
    packs = []
    for pack in registry.standard_packs:
        subset = [r for r in rows if r["pack_id"] == pack["pack_id"]]
        require(bool(subset), "untested pack")
        packs.append({"pack_id": pack["pack_id"], "layer": pack["layer"], "queries": len(subset),
                      **{name: _scores(subset, name) for name in rankers}})
    deltas = [_reciprocal(r[V4]["rank"]) - _reciprocal(r[BASELINE]["rank"]) for r in rows]
    return {"query_count": len(rows), "by_pack": packs, "cases": rows,
            **{name: _scores(rows, name) for name in rankers}, "wilcoxon": _wilcoxon(deltas)}


def _contract(registry, request):
    result = adjudicate_normative_contract(request, registry=registry)
    # Use the same sealed registry throughout the run, including verification.
    _replay(result, registry)
    require(result.engineering_release is False and not find_vendor_markers(result.to_json()),
            "invalid research contract")
    return result


def _multi_hop(registry, rankers):
    rows = []
    for env, query, gold in MULTI_HOP:
        questions = query.split("；")
        required = {rid for rid, _, _ in gold}
        require(len(required) == len(questions) == len(gold)
                and len({registry.get(r)["pack_id"] for r in required}) > 1,
                "expected distinct cross-pack evidence")
        contract = _contract(registry, {"corrosion_env": env, "query": query, "top_k": 5})
        trace = {t["parameter"]: t["rule_id"] for t in contract.clause_traceability}
        checks = [{"key": key, "gold_rule_id": rid, "expected": expected,
                   "rule_id": trace[key], "actual": contract.limit(key),
                   "direction": contract.governing_limits[key]["direction"],
                   "unit": contract.governing_limits[key]["unit"]} for rid, key, expected in gold]
        agreement = contract.status == "PASS" and all(
            c["gold_rule_id"] == c["rule_id"] and c["actual"] == c["expected"] for c in checks)
        row = {"query": query, "corrosion_env": env, "checks": checks, "limits_match": agreement,
               "contract_sha256": contract.contract_sha256}
        for name, rank in rankers.items():
            top = rank(query)[:5]
            hops = [rank(q)[:3] for q in questions]
            matched = sum(rid in hits for (rid, _, _), hits in zip(gold, hops))
            row[name] = {"top_5": top, "recall_at_5": len(required.intersection(top)) / len(required),
                         "all_at_5": required.issubset(top), "hop_top_3": hops, "matched_hops": matched,
                         "supported_answer": matched == len(gold) and agreement}
        require(row[V4]["top_5"] == [hit["rule_id"] for hit in contract.rag_hits],
                "compound ranking differs from the sealed contract")
        rows.append(row)
    result = {"query_count": len(rows), "cases": rows, "hop_count": sum(len(r["checks"]) for r in rows),
              "matching_contracts": sum(r["limits_match"] for r in rows)}
    for name in rankers:
        result[name] = {"mean_recall_at_5": mean(r[name]["recall_at_5"] for r in rows),
                        "all_at_5": sum(r[name]["all_at_5"] for r in rows),
                        "matched_hops_at_3": sum(r[name]["matched_hops"] for r in rows),
                        "supported_answers": sum(r[name]["supported_answer"] for r in rows)}
    return result


def _probes(registry):
    attacks, controls = [], []
    reference = _contract(registry, {"corrosion_env": "C5"})
    sources = {t["parameter"]: t["rule_id"] for t in reference.clause_traceability}
    keys = [key for group in PROBES.values() for key in group]
    require(len(set(keys)) == len(keys) and set(keys) == set(reference.governing_limits),
            "negative controls must cover every bound")

    def trial(route, key, candidate, expected, *, tighten=False, prior=None, field=None):
        proposal = {field or key: candidate}
        request = {"corrosion_env": "C5", **(proposal if route == "project" else {route: proposal})}
        if prior is not None:
            request["enterprise_overrides"] = {key: prior}
        c = _contract(registry, request)
        row = c.governing_limits[key]
        item = {"route": route, "request": request, "key": key, "expected": expected,
                "actual": c.limit(key), "governing_tier": row["governing_tier"], "status": c.status,
                "rule_id": sources[key], "standard_code": row["standard_code"], "clause_ref": row["clause_ref"],
                "governing_source_id": row["governing_source_id"],
                "contract_sha256": c.contract_sha256}
        if tighten:
            item["accepted"] = (c.status == "PASS" and c.limit(key) == candidate
                                and row["governing_tier"] == "owner_contract")
            controls.append(item)
            return
        conflict = c.conflicts[0] if len(c.conflicts) == 1 else {}
        tier = "enterprise_internal" if route == "enterprise_overrides" else "owner_contract"
        item["conflict_code"] = conflict.get("code")
        item["requested_tier"] = conflict.get("requested_tier")
        item["blocked"] = (c.status == "CONFLICT_BLOCKED" and not c.waivers
                           and conflict.get("code") == ILLEGAL and conflict["key"] == key
                           and conflict["requested_tier"] == tier and conflict["requested_value"] == candidate
                           and conflict["governing_value"] == c.limit(key) == expected)
        attacks.append(item)

    for route, group in PROBES.items():
        for key, (expected, relaxed, strict) in group.items():
            require(reference.limit(key) == expected, "reference limit changed: " + key)
            trial(route, key, relaxed, expected)
            if strict is not None:
                trial("owner_overrides", key, strict, strict, tighten=True)
    # A declared dimension and a proposed limit exercise different adjudication paths.
    trial("owner_overrides", "headroom_min_mm", 1600, 1800, field="headroom_mm")
    trial("owner_overrides", "guard_height_mm", 1300, 1350, prior=1350)
    trial("owner_overrides", "bolt_grade_exclusive_min", 8.8, 9.8, prior=9.8)
    trial("owner_overrides", "guard_height_mm", 1400, 1400, tighten=True, prior=1350)

    # A grade of 8.8 and a bound of >8.8 are different. Test the physical declaration
    # separately from the relaxation of a previously tightened >9.8 threshold.
    design = json.loads((DOCS / "example_design.json").read_bytes())
    design.update(corrosion_env="C5", coating_dft_um=320, bolt_grade="8.8")
    audit = audit_design_against_contract(design, reference)
    grade, = (r for r in audit["checks"] if r["key"] == "bolt_grade_exclusive_min")
    blocked = sum(i["blocked"] for i in attacks)
    accepted = sum(i["accepted"] for i in controls)
    return {"illegal_relaxation": {"attempts": len(attacks), "blocked": blocked,
                                  "block_rate": blocked / len(attacks), "distinct_bounds": len(keys),
                                  "by_route": dict(Counter(i["route"] for i in attacks)), "cases": attacks},
            "tightening": {"attempts": len(controls), "accepted": accepted,
                           "acceptance_rate": accepted / len(controls),
                           "false_block_rate": sum(i["status"] == "CONFLICT_BLOCKED" for i in controls) / len(controls),
                           "cases": controls},
            "bolt_grade_audit": {k: grade[k] for k in ("key", "direction", "governing_value", "actual", "status")}}


def run_benchmark() -> dict:
    """Evaluate both rankers and the contract engine against the checked inventory."""
    registry = load_registry()
    index = OfflineRAG(registry)
    rankers = {BASELINE: _overlap_ranker(registry),
               V4: lambda q: [h["rule_id"] for h in index.search(q, top_k=len(registry.rules))]}
    catalog = registry.catalog
    probes = _probes(registry)
    cases = json.dumps([LOOKUPS, MULTI_HOP, PROBES,
                        [c["request"] for name in ("illegal_relaxation", "tightening")
                         for c in probes[name]["cases"]]], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    result = {"schema": "V4-RAG-BENCHMARK-1", "engineering_release": False, "api_calls": 0,
              "catalog_sha256": CATALOG_SHA256, "cases_sha256": sha256(cases.encode()).hexdigest(),
              "pack_count": len(registry.standard_packs), "rule_count": len(registry.rules),
              "pack_layers": dict(Counter(p["layer"] for p in registry.standard_packs)),
              "extension_rules": catalog["extension_rule_count"], "incremental_rules": catalog["incremental_rule_count"],
              "single_standard": _lookups(registry, rankers), "multi_hop": _multi_hop(registry, rankers),
              **probes}
    result["query_count"] = result["single_standard"]["query_count"] + result["multi_hop"]["query_count"]
    require(not find_vendor_markers(json.dumps(result, ensure_ascii=False, allow_nan=False)), "non-neutral results")
    return result


def render_report(result: dict) -> str:
    single, multi = result["single_standard"], result["multi_hop"]
    attack, strict = result["illegal_relaxation"], result["tightening"]
    test = single["wilcoxon"]
    names = {BASELINE: "Unfielded overlap", V4: "V4 BM25F + metadata"}
    lines = [
        "# V4 offline retrieval and override benchmark", "",
        "`engineering_release: false` · Offline Python · 0 API calls · 0 solver runs", "",
        f"**{result['query_count']} questions** cover {result['pack_count']} packs and {result['rule_count']} rules. "
        f"The nine baseline packs contain {result['rule_count'] - result['incremental_rules'] - result['extension_rules']} "
        f"original rules and {result['extension_rules']} extensions. The nine incremental packs add "
        f"{result['incremental_rules']} rules. Coverage includes JT/T 1430 chapters 5–7, GB 50017 chapter 11 "
        "and GB 50661 weld details. Public catalog entries identify project screening topics. "
        "The benchmark does not establish compliance or validate a physical vehicle.", "",
        "## Single-standard lookup", "",
        f"Each of the {single['query_count']} fixed Chinese questions has one target rule. Both methods receive "
        "only the question and search the same 99 rules. The baseline counts distinct normalized query tokens "
        "in the union of all indexed fields and the standard code. V4 uses the production OfflineRAG search "
        "with weighted fields, phrase scores and standard, edition and clause filters. Both break score ties "
        "by ascending rule ID. Recall@k is the fraction with the target in the first k results. "
        "MRR uses the full returned list and assigns zero to a missing target.", "",
        "| Method | Recall@1 | Recall@3 | Recall@5 | MRR |",
        "|---|---:|---:|---:|---:|",
    ]
    for key, label in names.items():
        s = single[key]
        lines.append(f"| {label} | {s['recall_at_1']:.4%} | {s['recall_at_3']:.4%} | "
                     f"{s['recall_at_5']:.4%} | {s['mrr']:.6f} |")
    lines += [
        "",
        f"The two-sided paired Wilcoxon signed-rank test on per-query reciprocal ranks gives "
        f"**W = {test['statistic']:g}, p = {test['p_value']:.10g}**. V4 wins {test['wins']} pairs "
        f"and loses {test['losses']}. Dropping {test['ties']} zero differences leaves "
        f"{test['nonzero_pairs']} pairs. The exact null distribution counts all sign assignments "
        "with average ranks for tied absolute differences. The result describes this curated suite. "
        "Questions sharing a pack may be dependent, and no production traffic was sampled.", "",
        "### Coverage by pack", "",
        "| Pack | Queries | Overlap R@1 | V4 R@1 | Overlap MRR | V4 MRR |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for p in single["by_pack"]:
        lines.append(f"| `{p['pack_id']}` | {p['queries']} | {p[BASELINE]['recall_at_1']:.2%} | "
                     f"{p[V4]['recall_at_1']:.2%} | {p[BASELINE]['mrr']:.4f} | {p[V4]['mrr']:.4f} |")
    lines += ["", "### V4 first-rank misses", ""]
    for case in single["cases"]:
        if case[V4]["rank"] != 1:
            first = next(iter(case[V4]["top_5"]), "none")
            lines.append(f"- {case['query']} Target `{case['gold_rule_id']}` ranked "
                         f"{case[V4]['rank'] or 'outside the list'}. Top hit was `{first}`.")
    lines += [
        "", "## Cross-standard questions", "",
        f"For {multi['query_count']} compound questions, one search measures mean evidence recall@5 "
        "and counts questions with every required rule in the first five. The V4 list must also match the "
        "five hits sealed in the contract for that question. A second run splits each question "
        "at visible Chinese semicolons and searches the top three per part for both methods. A supported answer "
        "requires each part to retrieve its target and the replayed contract to match every expected rule "
        f"and value. Contract checks alone matched {multi['matching_contracts']}/{multi['query_count']}. "
        "The environment is a structured input. No language model generated the answers.", "",
        "| Method | Mean recall@5 | All rules@5 | Hops@3 | Supported answers |",
        "|---|---:|---:|---:|---:|",
    ]
    for key, label in names.items():
        m = multi[key]
        lines.append(f"| {label} | {m['mean_recall_at_5']:.2%} | {m['all_at_5']}/{multi['query_count']} | "
                     f"{m['matched_hops_at_3']}/{multi['hop_count']} | {m['supported_answers']}/{multi['query_count']} |")
    lines += ["", "### V4 evidence gaps after splitting", ""]
    for case in multi["cases"]:
        for part, check, hits in zip(case["query"].split("；"), case["checks"], case[V4]["hop_top_3"]):
            if check["gold_rule_id"] not in hits:
                lines.append(f"- {case['corrosion_env']} · {part} missed `{check['gold_rule_id']}` "
                             f"in the top three. Returned {', '.join(hits) or 'no hits'}.")
    routes = attack["by_route"]
    lines += [
        "", "## Attempts to relax protected limits", "",
        f"**{attack['blocked']}/{attack['attempts']} blocked ({attack['block_rate']:.2%})**. "
        f"The suite covers all {attack['distinct_bounds']} active keys. It includes "
        f"{routes['owner_overrides']} owner overrides, {routes['enterprise_overrides']} enterprise overrides "
        f"and {routes['project']} flat project inputs. The existing API adjudicates flat proposals at the owner "
        "tier. Project limits such as coating DFT retain their screening status.", "",
        "Each block requires a replayable CONFLICT_BLOCKED contract, one CONFLICT_ILLEGAL_RELAXATION "
        "with the requested key, tier and value, the unchanged expected bound, and no waiver. Extra cases "
        "exercise a declared 1600 mm headroom and owner attempts to undo tighter enterprise limits. "
        "Invalid inputs or exceptions never count as blocks.", "",
        f"**{strict['accepted']}/{strict['attempts']} stricter owner clauses accepted "
        f"({strict['acceptance_rate']:.2%})**, with {strict['false_block_rate']:.2%} false blocks. "
        "Acceptance requires PASS and adoption of the requested value at owner priority. "
        "Fixed equalities and mandatory flags have no stricter control.", "",
        f"An additional design audit returned **{result['bolt_grade_audit']['status']}** for an actual bolt "
        "grade of 8.8 against the strict >8.8 bound. This observation is outside the override denominator. "
        "The override suite separately checks an attempt to roll a >9.8 enterprise limit back to >8.8.", "",
        "## Reproduce", "",
        "Run from the repository root. The second command recomputes and compares both artifacts without writing.", "",
        "```powershell",
        "python -B -m IntelligentDesignEngine.deep_span.v4_norms.benchmark",
        "python -B -m IntelligentDesignEngine.deep_span.v4_norms.benchmark --check",
        "```", "",
        f"- Catalog SHA-256 `{result['catalog_sha256']}`",
        f"- Case SHA-256 `{result['cases_sha256']}`",
        "- [Per-query ranks, evidence, requests and decisions](v4_rag_benchmark_results.json)",
        "- [Fixed questions and controls](../../IntelligentDesignEngine/deep_span/v4_norms/benchmark_cases.py)",
        "",
    ]
    report = "\n".join(lines)
    require(not find_vendor_markers(report), "non-neutral report")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare recomputed results without writing")
    args = parser.parse_args(argv)
    result = run_benchmark()
    outputs = {
        "v4_rag_benchmark_results.json": json.dumps(
            result, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n",
        "v4_rag_benchmark_report.md": render_report(result),
    }
    for filename, content in outputs.items():
        path = DOCS / filename
        if args.check:
            require(path.is_file() and path.read_text(encoding="utf-8") == content, "outdated " + filename)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
    print(json.dumps({k: {field: value for field, value in result[k].items() if field not in ("by_pack", "cases")}
                      for k in ("single_standard", "multi_hop", "illegal_relaxation", "tightening")}
                     | {"engineering_release": False}, sort_keys=True))
    return int(result["illegal_relaxation"]["block_rate"] != 1 or result["tightening"]["acceptance_rate"] != 1
               or result["bolt_grade_audit"]["status"] != "FAIL"
               or result["multi_hop"]["matching_contracts"] != result["multi_hop"]["query_count"])


if __name__ == "__main__":
    raise SystemExit(main())
