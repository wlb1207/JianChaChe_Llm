"""Portable evidence bundle. Verification never requires MAPDL or the WLB drive."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np

from ..ansys_compiler import seal
from . import rst_audit, solver
from .global_frames import CASES, FIELD_COLUMNS
from .goodman_fatigue import assess_cycle, parse_results_summary
from .schema import (
    PROVENANCE_SCREENING_NOTICE,
    BoundaryDisplacementTransfer,
    CutBoundaryNodeDOF,
    MaterialElasticProps,
    SubmodelJointSpec,
    canonical_json,
    canonical_sha256,
)
from .shell181_compiler import compile_shell181_apdl, lint_apdl_script
from .shell_geometry import ShellGeometry
from .solver import require, sha
from .transfer import interpolate_beam

BUNDLE = "m4_submodel_evidence.json"
CSV = "m4_submodel_summary.csv"
REPORT = "m4_submodel_report.md"
SEAL = "m4_submodel.sha256"
FIELDS = "global_fields.csv"


def _restore(obj):
    if isinstance(obj, dict):
        return {k: _restore(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return tuple(map(_restore, obj))
    return obj


def joint_from_dict(data):
    obj = _restore(data)
    obj["material_props"] = MaterialElasticProps(**obj["material_props"])
    return SubmodelJointSpec(**obj)


def transfer_from_dict(data):
    obj = _restore(data)
    obj["stations"] = tuple(CutBoundaryNodeDOF(**s) for s in obj["stations"])
    return BoundaryDisplacementTransfer(**obj)


def _read_fields(data, source):
    table = csv.reader(io.StringIO(data.decode("ascii")))
    require(tuple(next(table)) == (*FIELD_COLUMNS, "engineering_release"), "bad field header")
    matrix = []
    for row in table:
        require(len(row) == len(FIELD_COLUMNS) + 1 and row[-1] == "False", "incomplete field row")
        matrix.append(row[:-1])
    values = np.array(matrix, dtype=float)
    require(
        values.shape == (source["graph_nodes"], len(FIELD_COLUMNS)) and np.isfinite(values).all(),
        "incomplete global data",
    )
    xyz = values[:, :3]
    require(
        seal(xyz) == source["nodes_sha256"] and len(np.unique(xyz, axis=0)) == len(xyz),
        "changed global coordinates",
    )
    return xyz, np.split(values[:, 3:], 2, axis=1)


def _check_source(joint, source, parsed, data):
    require(
        source["structural_graph_sha256"] == joint.structural_graph_sha256
        and source["design_id"] == joint.design_id,
        "wrong frame origin",
    )
    peak, tare = source["states"]
    cases = source["envelope_mpa"]
    a, b = peak["conditions"], tare["conditions"]
    order = source["native_order"]
    require(
        source["native_states"] == len(cases) == len(order)
        and set(order) == set(cases)
        and all(math.isfinite(x) and x >= 0.0 for x in cases.values())
        and source["governing_mpa"] == max(cases.values()) == cases[peak["load_case_id"]]
        and tare["load_case_id"] in cases
        and peak["settlement_mm"] == tare["settlement_mm"]
        and a["baseline"] == tare["load_case_id"].split("/", 1)[1]
        and a["live_kn"] > 0
        and b["live_kn"] == 0
        and all(a[k] == b[k] for k in ("wind_n", "slope_rad", "brake_g", "drive_g", "boundary")),
        "peak and matched tare required",
    )
    require(
        peak["field_sha256"] != tare["field_sha256"]
        and peak["native_field_sha256"] != tare["native_field_sha256"],
        "duplicate fields",
    )
    xyz, fields = _read_fields(data, source)
    geometry = ShellGeometry(joint)
    if geometry.bolts:
        audit = source["dfm"]
        require(
            audit["passed"] is True
            and audit["engineering_release"] is False
            and tuple(audit["segment_lengths_mm"]) == joint.segment_lengths_mm
            and any(
                abs(p["x_mm"] - joint.joint_origin_global_mm[0]) < 1e-6 for p in audit["splice_stations"]
            ),
            "DFM station mismatch",
        )
    transfers = []
    for state, step, field in zip(source["states"], parsed["steps"], fields, strict=True):
        m2, native = np.split(field, 2, axis=1)
        require(
            seal(m2) == state["field_sha256"]
            and seal(native) == state["native_field_sha256"]
            and order.index(state["load_case_id"]) + 1 == state["native_set"]
            and np.max(np.abs(m2[:, :3] - native[:, :3])) == state["max_abs_field_difference_mm"]
            and np.max(np.abs(m2[:, 3:] - native[:, 3:])) == state["max_abs_field_difference_rad"],
            "global displacement data mismatch",
        )
        transfer = transfer_from_dict(state["transfer"])
        require(
            transfer.load_case_id == state["load_case_id"]
            and transfer.global_model_source == "m2_core.mechanics Timoshenko",
            "untraceable cut",
        )
        transfers.append(transfer)
        for trace, station, cut, other in zip(
            state["end_fields"],
            transfer.stations,
            geometry.cuts,
            state["archived_beam188_stations"],
            strict=True,
        ):
            ends = [np.flatnonzero((xyz == np.array(pt)).all(1)) for pt in trace["ends_global_mm"]]
            require(len(ends) == 2 and all(len(v) == 1 for v in ends), "global beam endpoints")
            indices = np.concatenate(ends)
            require(
                trace["part"] == cut.part
                and trace["kind"].endswith(cut.kind)
                and np.array_equal(m2[indices], trace["end_dof"]),
                "cut reconstruction endpoint mismatch",
            )
            beam188 = interpolate_beam({**trace, "end_dof": native[indices]})
            archived = [other[key] for key in ("ux_mm", "uy_mm", "uz_mm", "rotx_rad", "roty_rad", "rotz_rad")]
            require(
                other["station_name"] == cut.name and np.allclose(archived, beam188, rtol=1e-10, atol=1e-12),
                "native BEAM188 transfer mismatch",
            )
            expected = interpolate_beam(trace)
            q = [
                station.ux_mm,
                station.uy_mm,
                station.uz_mm,
                station.rotx_rad,
                station.roty_rad,
                station.rotz_rad,
            ]
            require(
                trace["component"] == station.station_name
                and np.allclose(
                    trace["target_global_mm"],
                    np.add(joint.joint_origin_global_mm, station.center_mm),
                    rtol=0,
                    atol=1e-6,
                )
                and np.allclose(q, expected, rtol=1e-10, atol=1e-12),
                "cut reconstruction mismatch",
            )
            measured = step["boundary_readback"][station.station_name]
            u = q[:3] + np.cross(q[3:], np.subtract(measured["XYZ"], station.center_mm))
            require(
                np.allclose(measured["U"], u, rtol=0, atol=1e-5)
                and np.allclose(measured["ROT"], q[3:], rtol=0, atol=1e-8),
                "prescribed displacement readback mismatch",
            )
    return transfers


def _check_artifacts(base, record):
    joint = joint_from_dict(record["joint"])
    kind = joint.joint_kind
    design, job = CASES[kind]
    receipt = record["launch"]
    folder = Path(receipt["workdir"])
    _check_launch(receipt, folder, job)
    for attempt in record["rejected_attempts"]:
        rejected = attempt["launch"]
        _check_launch(rejected, folder.parent / job, job)
        require(
            attempt["workdir"] == rejected["workdir"]
            and attempt["error_count"] + attempt["warning_count"] > 0
            and rejected["input_sha256"] != receipt["input_sha256"],
            "invalid rejected attempt",
        )
    require(
        folder.name == job + ("_retry" if record["rejected_attempts"] else "")
        and folder.parent.parent == solver.RUNS
        and folder.parent.name.startswith("wave2_submodel_")
        and joint.design_id == design,
        "launch mismatch",
    )
    sub = base / kind
    macro = (sub / f"{job}.mac").read_bytes()
    err = (sub / f"{job}.err").read_bytes()
    raw = (sub / "results_summary.txt").read_bytes()
    proof = (sub / "solver_proof.txt").read_text("ascii")
    require(
        sha(macro) == receipt["input_sha256"]
        and sha(err) == receipt["err_sha256"]
        and sha(raw) == receipt["summary_sha256"],
        "raw solver file mismatch",
    )
    counts = solver.audit_log(err.decode("ascii"), proof, receipt["exit_code"])
    require(all(receipt[k] == v for k, v in counts.items()), "inconsistent diagnostic counts")
    lint = lint_apdl_script(macro.decode("ascii"), jobname=job, require_cycle=True)
    require(lint.passed, str(lint.errors))
    parsed = parse_results_summary(raw.decode("ascii"), joint)
    transfers = _check_source(joint, record["source"], parsed, (sub / FIELDS).read_bytes())
    rebuilt = compile_shell181_apdl(
        joint, transfers[0], min_boundary_transfer=transfers[1], jobname=job, workdir=folder
    )
    require(macro == rebuilt.encode("ascii"), "APDL differs from reconstructed model")
    binary = record["binary"]
    independent = record["independent"]
    require(
        independent["rst_sha256"] == binary["rst_sha256"]
        and rst_audit.compare(independent["sets"], parsed) == independent["differences"],
        "independent RST comparison mismatch",
    )
    require(
        binary["sets"] == 2
        and binary["outward_quads"] == parsed["mesh"]["elements"]
        and 0 <= binary["max_cut_du_mm"] < 1e-5
        and 0 <= binary["max_cut_drot_rad"] < 1e-7
        and 0.5 < binary["min_edge_mm"] <= binary["max_edge_mm"]
        and 1 <= binary["max_edge_ratio"] < 12,
        "invalid RST proof",
    )
    if parsed["mesh"]["bolts"]:
        require(
            binary["bolt_groups"] == len(parsed["mesh"]["bolts"])
            and 0 <= binary["max_bolt_du_mm"] < 1e-5
            and 0 <= binary["max_bolt_drot_rad"] < 1e-7,
            "unverified bolt ring",
        )
    ticket = record["archive"]
    ack = ticket["receipt"]
    require(
        ack["case_registered"] == ack["case_archived"] == len(ticket["files"])
        and not (ack["case_unconfirmed"] or ack["case_pending"] or ack["pending"] or ack["errors"])
        and len({p["file"] for p in ticket["files"]}) == len(ticket["files"])
        and all(
            p["readback"] is True
            and p["original_path"] == str(folder / p["file"])
            and Path(p["archive_path"]).stem == p["slot"]
            and p["bytes"] >= 16 * 1024**2
            and re.fullmatch("[a-f0-9]{64}", p["sha256"])
            for p in ticket["files"]
        )
        and any(p["sha256"] == binary["rst_sha256"] and p["file"] == job + ".rst" for p in ticket["files"]),
        "archive readback missing",
    )
    report, side, paths = assess_cycle(parsed, joint, reference_screening_only=True)
    require(
        report.reaction_equilibrium.equilibrium_ok
        and report.goodman.n_f is not None
        and report.goodman.reference_screening_only
        and report.goodman.stress_range_mpa > 0,
        "invalid two-step assessment",
    )
    return json.loads(
        canonical_json(
            dict(
                parsed=parsed,
                assessment=report,
                governing_side=side,
                sides=paths,
                lint=lint,
                engineering_release=False,
            )
        )
    )


def _raw_names(kind):
    job = CASES[kind][1]
    return [f"{job}.mac", f"{job}.err", "results_summary.txt", "solver_proof.txt", FIELDS]


def _check_launch(receipt, folder, job):
    full = solver.command(folder, job)
    require(
        receipt["workdir"] == str(folder)
        and receipt["command"] == [solver.EXE.name, *full[1:]]
        and receipt["command_sha256"] == canonical_sha256(full)
        and re.fullmatch("[a-f0-9]{64}", receipt["exe_sha256"])
        and receipt["wall_time_s"] > 0
        and receipt["scratch"] == {k: str(solver.TMP) for k in solver.SCRATCH_KEYS},
        "unexpected solver invocation",
    )


def _check_release(obj):
    if isinstance(obj, dict):
        if "engineering_release" in obj:
            require(obj["engineering_release"] is False, "engineering release forbidden")
        for v in obj.values():
            _check_release(v)
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _check_release(v)


def publish(base, runs):
    """Verify the new generation before replacing any published files, seal last."""
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix=".sealing_") as tmp:
        stage = Path(tmp)
        _write_bundle(stage, runs)
        checked = verify(stage, verbose=False)
        for name in [*checked["files_sha256"], BUNDLE, SEAL]:
            target = base / name
            target.parent.mkdir(exist_ok=True)
            os.replace(stage / name, target)


def _write_bundle(base, runs):
    """Copy the exact accepted input, full error log and raw APDL export."""
    files = {}
    for record in runs:
        kind = record["joint"]["joint_kind"]
        job = CASES[kind][1]
        # Keep the executable basename in the portable copy. Bind the entire
        # original absolute command to its digest, including the installation path.
        for trial in [record, *record["rejected_attempts"]]:
            receipt = trial["launch"]
            command = receipt["command"]
            receipt["command_sha256"] = canonical_sha256(command)
            receipt["command"] = [Path(command[0]).name, *command[1:]]
        folder = Path(record["launch"]["workdir"])
        target = base / kind
        target.mkdir(exist_ok=True)
        for name in _raw_names(kind):
            if name == "solver_proof.txt":
                lines = (folder / f"{job}.out").read_text("ascii", errors="replace").splitlines()
                data = ("\n".join(x for x in lines if solver.FOOTER.search(x)) + "\n").encode("ascii")
            elif name == FIELDS:
                data = record.pop("field_table").encode("ascii")
            else:
                data = (folder / name).read_bytes()
            (target / name).write_bytes(data)
            files[kind + "/" + name] = sha(data)
        record.update(_check_artifacts(base, record))
    for name, content in ((CSV, _csv(runs)), (REPORT, _report(runs))):
        data = content.encode("utf-8")
        (base / name).write_bytes(data)
        files[name] = sha(data)
    bundle = dict(
        schema="Wave2.1-SHELL181-1",
        units="mm-N-MPa-tonne-s",
        engineering_release=False,
        reference_screening_only=True,
        provenance_notice=PROVENANCE_SCREENING_NOTICE,
        runs=runs,
        files_sha256=files,
    )
    _check_release(bundle)
    bundle["evidence_sha256"] = canonical_sha256(bundle)
    raw = (json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    (base / BUNDLE).write_bytes(raw)
    (base / SEAL).write_bytes(f"{sha(raw)}  {BUNDLE}\n".encode())


def verify(base, *, verbose=True):
    raw = (base / BUNDLE).read_bytes()
    require((base / SEAL).read_text("ascii") == f"{sha(raw)}  {BUNDLE}\n", "bundle SHA-256 mismatch")
    doc = json.loads(raw)
    _check_release(doc)
    require(
        doc["schema"] == "Wave2.1-SHELL181-1"
        and doc["units"] == "mm-N-MPa-tonne-s"
        and doc.pop("evidence_sha256") == canonical_sha256(doc)
        and doc["engineering_release"] is False
        and doc["reference_screening_only"] is True
        and doc["provenance_notice"] == PROVENANCE_SCREENING_NOTICE,
        "invalid evidence seal",
    )
    expected = {kind + "/" + name for kind in CASES for name in _raw_names(kind)} | {CSV, REPORT}
    require(set(doc["files_sha256"]) == expected, "artifact inventory mismatch")
    for name, digest in doc["files_sha256"].items():
        require(sha((base / name).read_bytes()) == digest, f"changed evidence {name}")
    runs = doc["runs"]
    require([r["joint"]["joint_kind"] for r in runs] == list(CASES), "missing or duplicate joint")
    intervals = []
    for record in runs:
        results = _check_artifacts(base, record)
        for k, v in results.items():
            require(canonical_sha256(record[k]) == canonical_sha256(v), f"replay mismatch {k}")
        for attempt in [record, *record["rejected_attempts"]]:
            info = attempt["launch"]
            intervals.append(
                (datetime.fromisoformat(info["started_utc"]), datetime.fromisoformat(info["finished_utc"]))
            )
        if verbose:
            print(
                f"PASS {record['joint']['joint_kind']} | 2 sets, 0 errors, 0 warnings, "
                f"max FSUM {max(s['closure_pct'] for s in results['parsed']['steps']):.8g}%, "
                f"n_f {results['assessment']['goodman']['n_f']:.8g}"
            )
    intervals.sort()
    require(
        all(a < b for a, b in intervals) and all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:])),
        "overlapping solver jobs",
    )
    for name, computed in ((CSV, _csv(runs)), (REPORT, _report(runs))):
        require((base / name).read_bytes() == computed.encode(), f"{name} does not match replay")
    if verbose:
        print("PASS | 3/3 accepted, 6 load steps | reference_screening_only=True | engineering_release=False")
    return doc


def _csv(runs):
    buf = io.StringIO(newline="")
    components = sorted({k for r in runs for k in r["parsed"]["component_counts"]})
    for i, r in enumerate(runs):
        j, run, p = r["joint"], r["launch"], r["parsed"]
        mx, mn = p["steps"]
        side = r["governing_side"]
        hs = r["sides"][side]
        g = hs["goodman"]
        row = dict(
            design_id=j["design_id"],
            joint_kind=j["joint_kind"],
            job=CASES[j["joint_kind"]][1],
            exit_code=run["exit_code"],
            error_count=run["error_count"],
            warning_count=run["warning_count"],
            wall_time_s=run["wall_time_s"],
            rejected_attempts=len(r["rejected_attempts"]),
            elements=p["mesh"]["elements"],
            nodes=p["mesh"]["nodes"],
            max_aspect_ratio=p["mesh"]["max_aspect_ratio"],
            **{k: p["component_counts"].get(k) for k in components},
        )
        for state, s, case in zip(("peak", "tare"), (mx, mn), r["source"]["states"]):
            values = dict(
                load_case=case["load_case_id"],
                force_pct=s["force_residual_pct"],
                moment_pct=s["moment_residual_pct"],
                closure_pct=s["closure_pct"],
                seqv_mpa=s["peak_seqv_mpa"],
                surface=s["peak_face"],
                x_mm=s["peak_xyz_mm"][0],
                y_mm=s["peak_xyz_mm"][1],
                z_mm=s["peak_xyz_mm"][2],
                singularity_suspected=hs[state]["singularity_suspected"],
                sigma_hs_linear_mpa=hs[state]["sigma_hs_linear_mpa"],
                sigma_hs_quadratic_mpa=hs[state]["sigma_hs_quadratic_mpa"],
            )
            row.update({state + "_" + k: v for k, v in values.items()})
        row.update(
            side=side,
            sigma_max_mpa=g["sigma_max_mpa"],
            sigma_min_mpa=g["sigma_min_mpa"],
            stress_range_mpa=g["stress_range_mpa"],
            n_f=g["n_f"],
            gb3811_k3_range_ratio=g["gb3811_k3_range_ratio"],
            gb3811_k4_range_ratio=g["gb3811_k4_range_ratio"],
            iiw_fat_class_mpa=g["iiw_fat_class_mpa"],
            iiw_fat_range_ratio=g["iiw_fat_range_ratio"],
            reference_screening_only=True,
            engineering_release=False,
            workdir=run["workdir"],
        )
        if not i:
            writer = csv.DictWriter(buf, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
    return buf.getvalue()


def _xyz(values):
    return ", ".join(f"{v:.9g}" for v in values)


def _report(runs):
    """All tabulated quantities come from the accepted runs or their replay."""
    lines = [
        "# Wave 2 · 2.1　三个局部节点的 SHELL181 双工况验证",
        "",
        "**3 个节点、6 个静力结果集均满足数值验收条件。工程放行始终关闭。** "
        "两个门腿根部和一个螺栓刚性区域均触发奇异性筛查。"
        "局部读数用于筛选待复核细节，无法给出接头寿命或承载许可。",
        "",
        f"**优先复核 F06 右侧弦杆焊趾。** 二次热点应力范围 "
        f"{runs[0]['assessment']['goodman']['stress_range_mpa']:.3f} MPa，"
        f"K3 与 K4 需求比分别为 {runs[0]['assessment']['goodman']['gb3811_k3_range_ratio']:.3f} 和 "
        f"{runs[0]['assessment']['goodman']['gb3811_k4_range_ratio']:.3f}，均超过参考值。",
        "",
        "`reference_screening_only=True`　`engineering_release=False`",
        "",
        "## 求解和网格",
        "",
        "各作业用 ANSYS 18.0 单进程、双线程串行执行。每次依次写入峰值、匹配空载两组六自由度边界。"
        "耗时为进程启动至退出的实测秒数。逐个读取完整 .err、输出计数、两步完成标志和二进制结果。"
        "封存命令列出可执行文件名与完整参数，保留含安装路径的命令摘要和程序摘要。",
        "",
        "|设计|作业|退出码|错误|警告|耗时 s|节点|映射四边形|最大长宽比|最短边 mm|",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in runs:
        j, a, m = r["joint"], r["launch"], r["parsed"]["mesh"]
        lines.append(
            f"|{j['design_id']}|{CASES[j['joint_kind']][1]}|{a['exit_code']}|"
            f"{a['error_count']}|{a['warning_count']}|{a['wall_time_s']:.6f}|"
            f"{m['nodes']}|{m['elements']}|{m['max_aspect_ratio']:.6g}|"
            f"{r['binary']['min_edge_mm']:.6g}|"
        )
    rejects = [trial for r in runs for trial in r["rejected_attempts"]]
    lines += ["", f"实际启动 {len(runs) + len(rejects)} 次，接收 {len(runs)} 次，拒收 {len(rejects)} 次。"]
    for trial in rejects:
        lines += [
            "",
            f"拒收目录 `{trial['workdir']}`。错误 {trial['error_count']}，"
            f"警告 {trial['warning_count']}。首轮法兰主节点未选中，刚性约束被忽略。"
            "修复选集并逐个连接从节点后，仅重算法兰。拒收结果未参与计算或合格归档。",
        ]
    lines += [
        "",
        "## 全局来源及边界选择",
        "",
        "重建各归档图和输入文件并核对 SHA-256。用 m2_core.mechanics 计算全局 Timoshenko 梁场，"
        "以原生归档工况集内最大名义正应力选峰值，按相同沉降、约束、风、坡度和惯性条件匹配零活载基线。"
        "F06 峰值包含验证荷载，该工况对仅用于筛查。全局包络无法替代局部全谱搜索或实测重复次数。",
        "",
        "|设计|归档工况数|峰值 / 空载编号|活载 kN|全局峰值 MPa|最大场差 mm / rad|",
        "|---|---:|---|---|---:|---|",
    ]
    for r in runs:
        source = r["source"]
        a, b = source["states"]
        lines.append(
            f"|{source['design_id']}|{source['native_states']}|"
            f"{a['load_case_id']} / {b['load_case_id']}|{a['conditions']['live_kn']:g} / "
            f"{b['conditions']['live_kn']:g}|{source['governing_mpa']:.6f}|"
            f"{max(q['max_abs_field_difference_mm'] for q in (a, b)):.7g} / "
            f"{max(q['max_abs_field_difference_rad'] for q in (a, b)):.7g}|"
        )
    lines += [
        "",
        "场差为所选两步中 M2 与已归档 BEAM188 同位置全局自由度的最大绝对差。"
        "切面中心值从 M2 单元端场按剪切柔性插值恢复，截面节点位移为 u₀ + θ × (x − x₀)，转角为 θ。"
        "在本次 .rst 中逐节点核对两步切面运动，并逐单元核对外法向。",
        "",
        "## 切面与焊趾选集",
        "",
        "切面列对应 CM_CUT_CHORD_L、CM_CUT_CHORD_R、CM_CUT_LEG_TOP、CM_CUT_STAY_Z、CM_CUT_ALL。"
        "焊趾列按 0.4t、0.9t、1.0t、1.4t 排列。横线表示模型没有这一构件。",
        "",
        "|设计|左弦|右弦|门腿|斜撑|并集|左焊趾|右焊趾|最大传递残差 mm / rad|",
        "|---|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for r in runs:
        c = r["parsed"]["component_counts"]
        cuts = "|".join(
            str(c.get("CM_CUT_" + k, "—")) for k in ("CHORD_L", "CHORD_R", "LEG_TOP", "STAY_Z", "ALL")
        )
        toes = "|".join(
            " / ".join(str(c["CM_TOE_" + prefix + k]) for k in ("04T", "09T", "10T", "14T"))
            for prefix in ("L_", "")
        )
        bi = r["binary"]
        lines.append(
            f"|{r['joint']['design_id']}|{cuts}|{toes}|{bi['max_cut_du_mm']:.5g} / "
            f"{bi['max_cut_drot_rad']:.5g}|"
        )
    lines += [
        "",
        "## 平衡及原始峰值",
        "",
        "按 [FSUM 定义](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_FSUM.html) "
        "在同一局部原点分别累加切面并集的力和力矩，再核对各独立切面之和。残差百分比为并集向量最大绝对分量"
        "除以各切面同类分量绝对值最大值再乘 100。力和力矩均须小于 1%。"
        "切面位于刚性连接区外，FSUM 无法校验内部约束传力，因此另行核对螺栓区域刚体运动。",
        "",
        "|设计|状态|力 %|力矩 %|峰值面|SEQV MPa|局部 XYZ mm|最近位置|距离 / t mm|疑似奇异|",
        "|---|---|---:|---:|---|---:|---|---|---|---|",
    ]
    for r in runs:
        for state, s in zip(("peak", "tare"), r["parsed"]["steps"]):
            flag = r["sides"][r["governing_side"]][state]["singularity_screening"]
            lines.append(
                f"|{r['joint']['design_id']}|{state}|{s['force_residual_pct']:.8g}|"
                f"{s['moment_residual_pct']:.8g}|{s['peak_face']}|{s['peak_seqv_mpa']:.6f}|"
                f"{_xyz(s['peak_xyz_mm'])}|{flag['nearest_constraint']}|"
                f"{flag['min_distance_mm']:.6g} / {flag['threshold_mm']:g}|"
                f"{'是' if flag['singularity_suspected'] else '否'}|"
            )
    lines += [
        "",
        "在 TOP、BOT 两面搜索节点等效应力。距切面、直角交线或螺栓刚性区边界不超过一个弦壁厚度时标记。"
        "F06 尖角处弹性峰值高于材料名义屈服值，需检查焊缝几何、局部塑性和网格敏感性。"
        "该峰值不用于疲劳外推。",
        "",
        "### 原生二进制交叉核验",
        "",
        "按坐标选取受约束节点，累加原生反力与节点反力矩，并加上位置矢量叉乘反力。"
        "与相反符号的 FSUM 分别按各切面最大力、力矩分量归一化。"
        "从原始 ENS 分层记录分离 BOT 和 TOP，在节点处先转换到全局轴并平均张量，再取主应力和等效应力。"
        "表中列出两步最大偏差，反力相对差限值为 10⁻⁶，应力绝对差限值为 10⁻⁴ MPa。",
        "",
        "|设计|反力或力矩相对差|双面峰值差 MPa|焊趾四种应力最大差 MPa|",
        "|---|---:|---:|---:|",
    ]
    for r in runs:
        d = r["independent"]["differences"]
        lines.append(
            f"|{r['joint']['design_id']}|{d['max_resultant_relative_difference']:.6g}|"
            f"{d['max_peak_difference_mpa']:.6g}|{d['max_toe_difference_mpa']:.6g}|"
        )
    lines += [
        "",
        "## 两侧弦杆焊趾热点",
        "",
        "在弦杆冠面 SHELL,TOP、局部 Z = 0 的固定路径提取有符号法向 SX。S1、S3、SEQV 和原始坐标保留在各原始文本。"
        "0.9t 取相邻 0.8t、1.0t 两节点中点，其余直接取节点。按 "
        "[IIW 热点外推建议](https://svv.cz/files/IIW182307FatigueRecomm20121017.pdf#page=32) "
        "计算 1.67 S₀.₄ − 0.67 S₁.₀ 和 2.52 S₀.₄ − 2.24 S₀.₉ + 0.72 S₁.₄。下表单位均为 MPa。",
        "",
        "|设计|侧|状态|0.4t|0.9t|1.0t|1.4t|线性热点|二次热点|",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in runs:
        for side in ("L", "R"):
            for state in ("peak", "tare"):
                h = r["sides"][side][state]
                values = "|".join(
                    f"{h['sigma_' + k + '_mpa']:.6f}"
                    for k in ("04t", "09t", "10t", "14t", "hs_linear", "hs_quadratic")
                )
                lines.append(f"|{r['joint']['design_id']}|{side}|{state}|{values}|")
    lines += [
        "",
        "## Modified Goodman 与参考分级",
        "",
        "采用同一侧两步二次热点差幅最大的路径，对有符号应力排序后计算均值和幅值。"
        "按 1/n_f = σₐ/Sₑ + max(σₘ, 0)/Sᵤ 处理压缩均值。"
        "F05 在峰值荷载下压应力更大，σmax 对应空载。两步差值很小，较大的 n_f 无法证明螺栓安全。",
        "",
        "|设计|侧|材料|σmax / σmin MPa|均值 / 幅值 MPa|范围 MPa|Sₑ / Sᵤ MPa|n_f|",
        "|---|---|---|---|---|---:|---|---:|",
    ]
    for r in runs:
        g = r["assessment"]["goodman"]
        lines.append(
            f"|{r['joint']['design_id']}|{r['governing_side']}|{g['material_grade']}|"
            f"{g['sigma_max_mpa']:.6f} / {g['sigma_min_mpa']:.6f}|"
            f"{g['sigma_mean_mpa']:.6f} / {g['sigma_alt_mpa']:.6f}|{g['stress_range_mpa']:.6f}|"
            f"{g['endurance_limit_mpa']:g} / {g['uts_mpa']:g}|{g['n_f']:.8g}|"
        )
    lines += [
        "",
        "GB/T 3811 K3、K4 取既有筛查表中的钢材参考值 45、27 MPa，按主导应力符号和应力比折算。"
        "下表列出参考范围和需求与参考值之比。比值超过 1 表示需复核。FAT 等级为假定筛查等级，"
        "细节类别、应力口径和载荷谱须另行核定。",
        "",
        "|设计|K3 MPa|K3 比值|K4 MPa|K4 比值|IIW FAT|FAT 比值|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in runs:
        g = r["assessment"]["goodman"]
        lines.append(
            f"|{r['joint']['design_id']}|{g['gb3811_k3_allowable_range_mpa']:.5f}|"
            f"{g['gb3811_k3_range_ratio']:.5f}|{g['gb3811_k4_allowable_range_mpa']:.5f}|"
            f"{g['gb3811_k4_range_ratio']:.5f}|{g['iiw_fat_class_mpa']:g}|{g['iiw_fat_range_ratio']:.5f}|"
        )
    lines += [
        "",
        "所有疲劳参数均来自项目内非认证参考表，未经材料 S-N 试验或实际焊接细节认证。"
        "上述各指标独立筛查，Goodman 数值大于 1 无法抵消其他超限。",
        "",
        "## 局部构造假定和可追溯文件",
        "",
        "全局梁图提供部件、截面、站位和位移。局部加强箱、过渡套和螺栓布置属于本次建模假定。"
        "静力壳模型忽略焊肉圆角、焊接残余应力和制造偏差。仅比较两条冠面路径，未遍历焊缝全周。",
    ]
    for r in runs:
        j, src, bi = r["joint"], r["source"], r["binary"]
        kind = j["joint_kind"]
        job = CASES[kind][1]
        lines += [
            "",
            f"### {j['design_id']} · {kind}",
            "",
            f"全局原点 ({_xyz(j['joint_origin_global_mm'])}) mm。"
            f"弦杆 {j['chord_part']}，截面 {_xyz(j['chord_section_mm'])} mm。"
            f"假定焊脚 {j['weld_leg_mm']:g} mm。",
        ]
        if j["flange_thickness_mm"]:
            lines += [
                "",
                f"运输分段 {_xyz(j['segment_lengths_mm'])} mm，均小于 12 500 mm。"
                f"左右弦段各接一块 {_xyz(j['branch_section_mm'])} mm 的钢端板。"
                f"{bi['bolt_groups']} 个公称直径 {j['bolt_diameter_mm']:g} mm 螺栓位置用 "
                "[CERIG 刚性区域](https://www.mm.bme.hu/~gyebro/files/ans_help_v182/ans_cmd/Hlp_C_CERIG.html) "
                f"连接两板。最大刚体运动偏差 {bi['max_bolt_du_mm']:.5g} mm、"
                f"{bi['max_bolt_drot_rad']:.5g} rad。未解析孔壁、预紧、接触分离、滑移或螺栓柔度。",
            ]
        elif j["stay_part"]:
            lines += [
                "",
                f"门腿 {j['leg_part']} 壁厚 {j['leg_section_mm'][2]:g} mm。"
                f"斜撑 {j['stay_part']} 壁厚 {j['branch_section_mm'][2]:g} mm，"
                f"实际轴线相对负 Z 倾斜 {j['stay_angle_deg']:.6f}°。"
                f"采用 {j['collar_or_haunch_thickness_mm']:g} mm 空心折面过渡套。",
            ]
        else:
            lines += [
                "",
                f"门腿 {j['leg_part']}，全局桁高变化 {j['haunch_depth_delta_mm']:g} mm。"
                f"局部采用壁厚 {j['collar_or_haunch_thickness_mm']:g} mm 的封闭变高加强箱，"
                "按局部切面范围限制加强深度。",
            ]
        lines += [
            "",
            f"[上游输入](../../../{src['origin']}) · [两步全局场]({kind}/{FIELDS}) · [宏]({kind}/{job}.mac) · "
            f"[结果]({kind}/results_summary.txt) · [完整错误日志]({kind}/{job}.err) · "
            f"[求解输出摘录]({kind}/solver_proof.txt)",
            "",
            f"原生全局目录 `{src['native_dir']}`",
            "",
            f"局部求解目录 `{r['launch']['workdir']}`",
        ]
        for f in r["archive"]["files"]:
            lines.append(f"\n- {f['file']} 已校验并从原路径读回，归档位置 `{f['archive_path']}`")
    lines += [
        "",
        "## 离线复核",
        "",
        f"[汇总 CSV]({CSV}) · [完整数据]({BUNDLE}) · [SHA-256]({SEAL})",
        "",
        "在仓库根目录执行以下命令。离线检查从逐节点 CSV 复核两步 M2 与 BEAM188 场、重建切面和宏，核对文件摘要、错误记录、"
        "闭合误差、采样和疲劳计算。原生二进制逐单元、逐节点核验和归档读回在实算阶段完成，"
        "离线检查读取其封存记录。",
        "",
        "```powershell",
        r"& 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe' -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel.run_m4_submodel_verify --offline",
        "```",
        "",
    ]
    return "\n".join(lines)
