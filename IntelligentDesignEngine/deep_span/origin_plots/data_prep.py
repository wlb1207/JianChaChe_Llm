"""Read the seven sealed inputs and build deterministic, full-precision tables."""
import csv
import hashlib
import io
import json
import math
from pathlib import Path
from statistics import mean, stdev
import subprocess

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"
OUT = DOCS / "origin_figures"
REV = "c665f3546f7ab6cdec80c3eb80405a19f8deafe6"
SHA = {
    "origin_data/fig1_ablation_16bridges.csv": "ab3d8975b4937457d895fb04839be2e4bfbb7050b0cfe75e634a64a89ae62a90",
    "origin_data/fig2_sequential_learning_20bridges.csv": "ab236e0b04bf65483e05fb97baaa282cc1e0a0f2ef62c3d906ebf0b661154959",
    "origin_data/fig3_flagship34_pareto_and_lock.csv": "b36e352c35b6065f28815780a59461668e5bc98441aa1c5786b89026f527d15d",
    "origin_data/fig4_ansys_multi_arch_and_gp_evolution.csv": "dc9463a0a3d0c4d9bfc79de783e5c4e72570659b1ed1a0a47035d76d80a0574b",
    "origin_data/fig5_blind6_codesign_and_repair.csv": "fd787ee0fda82b5ca25392794627f3104ca3257ba607577050749c3788f83d3f",
    "deep_span_unified_step1_evidence.json": "d11f683d4919dff2dd76e6950de59b39e97bb470fb888fa28da6706d958c969e",
    "deep_span_step2_intel_evidence.json": "728f7f2fc7daf6b0ad7e2da4f6a5811d4371e8b7d8854a9f345e96961f835861",
}
STEMS = (
    "Fig1_MultiArch_ANSYS_and_ShellSubmodel",
    "Fig2_Ablation_16Bridges_Convergence_and_PerBridge",
    "Fig3_Sequential_Learning_20Bridges_Evolution",
    "Fig4_Flagship34_Pareto_Conflict_and_Lock",
    "Fig5_Solver_Fidelity_and_OnlineGP_Evolution",
    "Fig6_Blind6_ANSYS_Causal_Repair_ClosedLoop",
)
MASTER = "Thesis_Origin2024_Scheme2_AllFigures.opju"
LIMIT = 235  # specified stress reference in MPa
ARCHIVE = .35  # specified decision boundary


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def source(name):
    path = DOCS / name
    if path.exists():
        raw = path.read_bytes()
    else:
        raw = subprocess.check_output(["git", "cat-file", "blob", f"{REV}:docs/{name}"], cwd=ROOT)
    require(digest(raw) == SHA[name], "source hash mismatch " + name)
    return raw


def inputs():
    *files, one, two = map(source, SHA)
    u, v = json.loads(one), json.loads(two)
    require(u["status"] == v["status"] == "PASS" and
            v["parents"]["unified_step1"] == u["sha256"], "upstream chain")
    tables = []
    for name, raw in zip(SHA, files):
        rows = v["tables"][Path(name).stem]
        require(v["bindings"]["repo"]["docs/" + name] == digest(raw), name)
        parsed = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        require(parsed == [{k: str(t) for k, t in row.items()} for row in rows], name)
        tables.append(rows)
    return u, v, *tables


def prepare():
    u, v, runs, stream, front, gp, blind = inputs()
    tables = {}

    def table(name, fields, rows):
        tables[name] = [fields.split(), *[list(row) for row in rows]]
        require(all(len(r) == len(tables[name][0]) for r in tables[name]), name)

    native = v["native"]
    before, after, b01, b03 = native
    fields = {r["name"]: r["fields"] for r in v["catalog"]}
    global_cases = [x["native"] for x in u["global_batches"]]
    vehicles = [(r["design"]["fields"]["span_mm"]/1000, n["stress_mpa"], n["tip_ratio"])
                for r, n in zip(u["vehicles"].values(), [x for x in global_cases
                                                        if not x["batch"].endswith("_MPP")], strict=True)]
    vehicles += [(fields[x["case"]]["span_mm"]/1000, x["stress_mpa"], x["arm"]) for x in (b01, b03)]
    table("Fig1a", "span_m stress_MPa arm_ratio arch", [(*r, label) for r, label in
          zip(sorted(vehicles), ("双轨", "双箱", "A型门架", "旗舰", "三轨", "四轨"), strict=True)])
    comp = u["comparison"]
    shells = [min((x["result"] for x in group), key=lambda x: x["h"]) for group in u["shells"]]
    table("Fig1b", "detail K3 K4 Z14 hotspot_MPa SHELL181", [
        (i, f["K3"], f["K4"], f["Z14"], s["hotspot_mpa"], s["shell181"])
        for i, (f, s) in enumerate(zip(comp["fatigue"], shells, strict=True))])

    arms = list(reversed(v["ablation"]))
    def sample(arm, n, bridge=None):
        values = [r["HV"] for r in runs if r["arm"] == arm["arm"] and r["evals"] == n
                  and (bridge is None or r["bridge"] == bridge)]
        require(len(values) == (48 if bridge is None else 3), "paired design")
        return values

    convergence = []
    for n in sorted({r["evals"] for r in runs}):
        samples = [sample(arm, n) for arm in arms]
        convergence.append([n, *map(mean, samples), *(stdev(s)/math.sqrt(len(s)) for s in samples)])
    table("Fig2a", "evals chief sens unguided fixed semChief semSens semUnguided semFixed", convergence)
    table("Fig2b", "bridge chief sens fixed", [(key, *(mean(sample(arm, 96, key)) for arm in
          (arms[0], arms[1], arms[3]))) for key in sorted({r["bridge"] for r in runs})])
    stats = next(r["bridges"] for r in v["statistics"] if r["metric"] == "hv96"
                 and r["comparator"] == arms[1]["arm"])
    tracks = ("Bayesian_Evolving_Chief", "Ungated_FlatRecipe", "Amnesic_Cold")
    stages = []
    for stage in sorted({r["stage"] for r in stream}):
        records = [[r for r in stream if r["stage"] == stage and r["track"] == t] for t in tracks]
        stages.append([stage, *(mean(r["hv36"] for r in rows) for rows in records),
                       mean(r["rate"] for r in records[0])])
    table("Fig3a", "stage chief flat cold feasibility", stages)
    table("Fig3b", "k active promoted failures", [(0, 0, 0, 0)] + [
        (r["k"], r["active"], r["promoted"], r["failures"]) for r in stream if r["track"] == tracks[0]])
    trace = v["immunity"]["trace"]
    alpha = trace[0]["alpha"]
    prior = alpha/(alpha+trace[0]["beta"]-1)
    table("Fig3c", "updates confidence", enumerate([prior] + [r["trust"] for r in trace]))
    table("Fig4a", "mass_t loss preference design_id", [
        (r["mass_kg"]/1000, r["loss"], r["preference"], r["design_id"]) for r in front if r["phase"] == "after"])
    tiers = []
    for negotiation in v["negotiations"]:
        options = [r for r in blind if r["case"] == negotiation["case"] and r["event"] == "relaxation"]
        for opt, row in zip(negotiation["options"], options, strict=True):
            require(all(opt[k] == row[k] for k in ("cost", "limit", "delta", "unit")), "tiers")
            scale = 1000 if row["unit"] == "kg" else 1
            tiers.append((row["case"][:3], opt["loss_ceiling"], row["cost"]/10000,
                          row["limit"]/scale, row["delta"]/scale, "t" if scale == 1000 else "kN"))
    table("Fig4b", "case loss_ceiling cost_10k limit delta unit", tiers)
    anchors = [(r["label"], r["python"][0], r["ansys"][0], "PASS") for r in u["gp"]["anchors"]]
    anchors += [(r["anchor"], r["python"], r["ansys"], r["status"]) for r in gp
                if r["metric"] == "stress_mpa" and r["n"] > 5]
    table("Fig5a", "anchor fast_MPa native_MPa status", anchors)
    center = mean(r[2] for r in anchors)
    r2 = 1-sum((x-y)**2 for _, x, y, _ in anchors)/sum((r[2]-center)**2 for r in anchors)
    table("Fig5b", "n stress_MPa tip_mm f1_Hz f2_Hz", [(n, *(next(r["rmse"] for r in gp
        if r["metric"] == metric and r["n"] == n) for metric in ("stress_mpa", "tip_mm", "f1_hz", "f2_hz")))
        for n in sorted({r["n"] for r in gp})])
    table("Fig6a", "job stress_ratio arm bay modes", [
        (r["job"], r["stress_mpa"]/LIMIT, r["arm"], r["bay"], r["dominant_in_band"]) for r in (before, after)])
    table("Fig6b", "case stress_ratio arm wheel bay span_m", [
        (r["case"][:3], r["stress_mpa"]/LIMIT, r["arm"], r["peak_kn"]/fields[r["case"]]["wheel_kn"],
         r["bay"], fields[r["case"]]["span_mm"]/1000) for r in (b01, after, b03)])
    summary = dict(seals=[u["sha256"], v["sha256"]], stress_limit=LIMIT, archive=ARCHIVE,
                   hotspot_drop=comp["hotspot_reduction_pct"], feasibility=[x["rate"] for x in arms],
                   wins=stats["w"], losses=stats["l"], p=stats["permutation_p"],
                   gain=100*(stages[1][1]/stages[1][3]-1), r2=r2,
                   max_error_pct=max(abs(x/y-1)*100 for _, x, y, _ in anchors),
                   drops=[100*(1-after[k]/before[k]) for k in ("stress_mpa", "arm")])
    return tables, summary


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def emit(directory, tables):
    directory.mkdir(exist_ok=True, parents=True)
    for name, rows in tables.items():
        (directory / (name+".csv")).write_bytes(csv_bytes(rows))


if __name__ == "__main__":
    emit(OUT / "csv", prepare()[0])
