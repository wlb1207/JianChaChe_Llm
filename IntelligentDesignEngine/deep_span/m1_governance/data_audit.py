"""Read-only evidence join. Never dereference run, RST or archive paths in the CSV."""

import csv
import hashlib
import io
import json
from collections import Counter
from decimal import Decimal
from itertools import combinations
from pathlib import Path

from .identities import require

ROOT = Path(__file__).resolve().parents[3]
CSV = "ThesisExperiments/Ch5_CrossSectionDesign/wave4c_clean_dataset.csv"
P35 = "docs/wave5_step1_p35_sensitivity_evidence.json"
DIAG = "docs/wave5_step1_pigp_v4_evidence.json"
REPORT = "docs/wave5_step1_p35_sensitivity_report.md"
IDS = ("clean40_sec_70x70x6", "w4c_al_4x6_100x100x6", "D_4x7")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sealed(path, expected):
    data = (ROOT / path).read_bytes()
    for candidate in (
        data,
        data.replace(b"\r\n", b"\n"),
        data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"),
    ):
        if sha(candidate) == expected:
            return candidate
    raise ValueError("input digest " + str(path))


def target_pairs(rows, keys):
    pairs = []
    for k, l in combinations(keys, 2):
        x = [(Decimal(r[k]), Decimal(r[l])) for r in rows]
        raw = max(abs(a - b) for a, b in x)
        flipped = max(abs(a + b) for a, b in x)
        if min(raw, flipped) == 0:
            pairs.append(
                {
                    "columns": [k, l],
                    "second_multiplier": 1 if raw == 0 else -1,
                    "raw_max_abs_difference": float(raw),
                    "normalized_max_abs_difference": float(min(raw, flipped)),
                    "count": len(rows),
                }
            )
    require(
        [(p["columns"], p["second_multiplier"]) for p in pairs]
        == [
            (["lc2_global_uymin_mm", "governing_down_mm"], -1),
            (["lc2_peak_stress_mpa", "combo_b_peak_mpa"], 1),
        ],
        "response equivalences",
    )
    return pairs


def audit_dataset():
    p = sealed(P35, "3d8cf57e2a10704a6e216ad4748b1bdb18e16093b07f69442d1410570f72531c")
    audit = json.loads(p)
    files = {k: sealed(k, audit["source_sha256"][k]) for k in (CSV, DIAG)}
    source = json.loads(files[DIAG])
    rows = list(csv.DictReader(io.StringIO(files[CSV].decode("utf-8-sig"))))
    records = source["historical_diagnostics"]["records"]
    by_id = {r["case_id"]: r for r in rows}
    diag = {d["case_id"]: d for d in records}
    require(
        len(rows) == len(by_id) == len(diag) == len(records) == 56 and by_id.keys() == diag.keys(),
        "cohort",
    )
    material = Counter(r["material"] for r in rows)
    bays = Counter(r["n1"] for r in rows)
    require(material == {"Q355B": 47, "6061-T6": 5, "Q460C": 4} and bays["4"] == 46, "strata")
    require(
        all(
            float(r["live_total_n"]) == 20000
            and float(r["wind_q_pa"]) == 125
            and r["cad_verified_domain"] == r["engineering_release"] == "False"
            for r in rows
        ),
        "domain",
    )
    pool = []
    for d in records:
        vals = d["global_usum_mm"]
        require(
            d["target_fields_matched"] == 7
            and set(vals) == set(audit["step_map"])
            and max(vals.values()) == d["peak_usum_mm"] == vals[d["peak_step"]],
            "diagnostic",
        )
        if (
            d["eqslv"] == "PCG"
            and d["nested_disjoint_z_reselections"] is True
            and d["peak_usum_mm"] > 1000
        ):
            pool.append(d["case_id"])
    pool.sort(key=lambda k: (-diag[k]["peak_usum_mm"], k))
    strata = Counter(by_id[k]["material"] for k in pool)
    require(
        len(pool) == audit["selection"]["drifting_pcg"] == 42
        and strata == audit["selection"]["materials"] == {"Q355B": 35, "6061-T6": 4, "Q460C": 3},
        "drift",
    )
    ab = [next(k for k in pool if (by_id[k]["material"] == "Q355B") == steel) for steel in (True, False)]
    require(
        [Path(k).name for k in ab] == list(IDS[:2]) and IDS[2] not in {Path(k).name for k in by_id},
        "A/B/C",
    )
    (mpp,) = [r for r in source["mpp"]["cases"] if r["case_id"] == IDS[2]]
    pairs = {}
    for letter, k, name, case in zip("ABC", [*ab, None], IDS, audit["cases"], strict=True):
        old = case["original_sha256"]
        require(
            case["case_id"] == name and old["case.rst"] != case["patched_sha256"]["case.rst"],
            "paired RST",
        )
        if k:
            row = by_id[k]
            require(
                old["case.rst"] == row["rst_sha256"]
                and old["registration.json"] == row["registration_sha256"]
                and old["case.mac"] == diag[k]["macro_sha256"]
                and old["metrics.csv"] == diag[k]["metrics_sha256"]
                and row["material"] == case["material"],
                "pair binding",
            )
        else:
            require(old["case.rst"] == mpp["rst_sha256"], "MPP binding")
            row = mpp["raw_targets"]
        for target in audit["target_order"]:
            r = case["responses"][target]
            require(round(float(row[target]), 4) == r["before"] == r["after"], "paired target")
        pairs[letter] = {
            "sample_id": name,
            "case_id": k,
            "in_dataset": k is not None,
            "source": "wave4c" if k else "external MPP corner",
            "original_rst": old["case.rst"],
            "patched_rst": case["patched_sha256"]["case.rst"],
        }
    fields = list(rows[0])
    geometry = (
        fields[fields.index("n1") : fields.index("material")]
        + fields[fields.index("arm_angle_deg") : fields.index("modal_f1")]
    )
    ledger = []
    for i, r in enumerate(rows):
        k = r["case_id"]
        d = diag[k]
        status = (
            "PAIRED_SENSITIVITY_ONLY"
            if k in ab
            else "UNVERIFIED_P35_DRIFT"
            if k in pool
            else "OUTSIDE_DRIFT_SCREEN"
        )
        ledger.append(
            dict(
                row_index_0=i,
                row_number_1=i + 1,
                csv_line=i + 2,
                case_id=k,
                sample_id=Path(k).name,
                status=status,
                material=r["material"],
                **{s: r[s] for s in geometry},
                eqslv=d["eqslv"],
                nested_disjoint_z_reselections=d["nested_disjoint_z_reselections"],
                peak_usum_mm=d["peak_usum_mm"],
                peak_step=d["peak_step"],
                drift_rank=pool.index(k) + 1 if k in pool else None,
                structure_fingerprint=r["structure_fingerprint"],
                engineering_release=False,
            )
        )
    q = [r for r in ledger if r["status"] == "UNVERIFIED_P35_DRIFT"]
    require(
        len(q) == len(set(pool) - set(ab)) == 40
        and "39 个漂移样本" in (ROOT / REPORT).read_text("utf-8-sig"),
        "correction",
    )
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(q[0]))
    writer.writeheader()
    writer.writerows(q)
    return {
        "engineering_release": False,
        "source_sha256": {k: sha(b) for k, b in {**files, P35: p}.items()},
        "count": len(rows),
        "materials": material,
        "bays": bays,
        "load_kn": 20,
        "wind_pa": 125,
        "cad_unverified": 56,
        "target_pairs": target_pairs(rows, audit["target_order"]),
        "distinct_up_to_sign": 5,
        "beam_vs_global_max_abs_mm": float(
            max(abs(Decimal(r["lc2_beam_uymin_mm"]) - Decimal(r["lc2_global_uymin_mm"])) for r in rows)
        ),
        "screen": "PCG AND nested_disjoint_z_reselections AND peak_usum_mm > 1000",
        "drift_count": len(pool),
        "drift_materials": strata,
        "paired": pairs,
        "historical_miscount": 39,
        "correction": "42 - 2 = 40. C is outside wave4c. No original row is cleared by this screen.",
        "quarantine_count": len(q),
        "rows": ledger,
    }, out.getvalue().encode("utf-8-sig")
