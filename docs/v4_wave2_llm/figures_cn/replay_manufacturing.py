"""图 6b 的只读复核。只在内存中还原封存的制造清单，标准输出为经验证的汇总。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import types

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BENCH = "ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.json"
FLAGS = "docs/v4_flagships/"
INDEX = FLAGS + "v4_flagships_evidence.json"
SPECS = tuple(FLAGS + name + "_m2.json" for name in ("fish", "custom"))


def require(ok, why):
    if not ok:
        raise ValueError(why)


def readonly(event, args):
    """No executables, network, CAD bindings, solver, file or directory mutation."""
    if event in {"subprocess.Popen", "os.system", "os.startfile", "os.spawn", "os.exec",
                 "socket.connect", "socket.bind", "os.mkdir", "os.rmdir", "os.remove",
                 "os.rename", "os.link", "os.symlink", "os.truncate", "os.chmod"}:
        raise PermissionError(event)
    if event == "open" and args[2] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_APPEND):
        raise PermissionError("仅可读入文件")
    if event == "import" and args[0].split(".")[0].lower() in {
            "ocp", "cadquery", "occ", "pythoncom", "win32com", "comtypes", "ansys", "openai"}:
        raise PermissionError("禁止启动外部引擎")


class DisabledReader:
    # A graph dependency imports the optional result reader even when no results
    # are read. Leave that interface inaccessible in this one read-only process.
    def __getattr__(self, name):
        raise PermissionError("禁止访问求解结果读取接口")


def freeze(value):
    if isinstance(value, list):
        return tuple(map(freeze, value))
    if isinstance(value, dict):
        return {k: freeze(v) for k, v in value.items()}
    return value


def sealed(path, expected=None):
    raw = (ROOT / path).read_bytes()
    if expected:
        require(hashlib.sha256(raw).hexdigest() == expected, "整车规格校验失败")
    doc = json.loads(raw.decode("utf-8-sig"))
    require(doc["engineering_release"] is False, "缺少研究标志")
    return doc


def replay():
    sys.dont_write_bytecode = True
    sys.addaudithook(readonly)
    sys.modules["ansys.mapdl"] = types.SimpleNamespace(reader=DisabledReader())
    sys.path.insert(0, str(ROOT))
    from IntelligentDesignEngine.deep_span.m1_physics import graph_dsl as dsl
    from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import build_envelope
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign, mfg_pack as pack

    bench, index = sealed(BENCH), sealed(INDEX)
    result = []
    for path in SPECS:
        source = sealed(path, index["file_hashes"][Path(path).name])
        fields = freeze(source["spec"])
        for key, constructor in (("bridge", dsl.Bridge), ("rails", dsl.Rails),
                                 ("access", dsl.Access), ("portal", dsl.Portal)):
            fields[key] = constructor(**fields[key])
        spec = dsl.Level3Graph(**fields)
        env = None
        if spec.bridge.obstacles:
            # The archive recentres the section at the mean rail coordinate.
            offset = statistics.mean(spec.rails.positions)
            polyline = [(x + offset, y) for x, y in source["contours"][0]]
            env = build_envelope(spec.name, spec.bridge.span / 1000, len(source["rails"]),
                                 polyline=polyline, obstacles=spec.bridge.obstacles)
        ref = bench["semantic_revisions"][spec.name]
        model = campaign.vehicle_manifest(spec, env, run_id="v41_2d_bench")
        require(model.manifest_sha256 == ref["revised_manifest_sha256"], "修订清单不符")
        parts = {p.part_key: p for p in model.parts}
        pipeline = bench["pipelines"]["semantic_ir_mfg_pack"]
        checked = 0
        for target, row in zip(bench["targets"], pipeline["rows"], strict=True):
            require(target["target_id"] == row["target_id"], "样本顺序不符")
            if target["design_id"] != spec.name or target["type"] != "part":
                continue
            part = parts[row["revised_target_id"].split("/")[1]]
            require(part.instance_count == row["paired_occurrences"] == row["quantity"],
                    "实例数量不符")
            require(part.part_no == row["revised_part_no"], "零件号不符")
            if row.get("mfg_drawing_id"):
                for field in ("mfg_drawing_id", "axis_length_mm", "finished_overall_length_mm",
                              "saw_blank_length_mm", "miter_orientation"):
                    require(getattr(part, field) == row[field], "抽样制造字段不符")
            checked += 1

        # The pure inventory and readback APIs return bytes without publishing
        # a file. Validate all three independent references before using a value.
        header, payload = pack._payload(model)
        audit = pack.readback(header, payload)
        require(audit["passed"] and not audit["errors"] and audit["engineering_release"] is False,
                "清单一致性检查未通过")
        payload[pack.AUDIT] = pack.canonical_bytes(audit) + b"\n"
        digests = {k: hashlib.sha256(v).hexdigest() for k, v in payload.items()}
        require(digests[pack.AUDIT] == ref["consistency_audit_sha256"], "一致性审计摘要不符")
        seal = pack.canonical_sha256(dict(header, file_sha256=digests))
        require(seal == ref["pack_sha256"], "全量制造包摘要不符")

        groups = list(pack._groups([p for p in model.parts if not p.ref_only and not p.bom_exclude]))
        require(len(groups) == audit["unique_drawings"], "图样分组不符")
        flanges = {g.part.mfg_drawing_id: len(g.ids) for g in groups
                   if g.part.kind == "bolted splice flange"}
        cuts = [[g.part.mfg_drawing_id, len(g.ids), g.part.axis_length_mm, g.part.saw_blank_length_mm]
                for g in groups if g.part.miter_orientation != "NONE"]
        require(sum(r[1] for r in cuts) == audit["miter_instances"], "斜切实例不符")
        maximum = max(round(r[3] - r[2], 6) for r in cuts)
        require(maximum == audit["miter_blank_minus_axis_mm"]["maximum"], "最大补长不符")
        result.append(dict(name=spec.name.split("_")[0], design=spec.name, source=path,
                           max_mm=maximum, ncut=audit["miter_instances"], cuts=cuts,
                           nplate=sum(flanges.values()), ndrawing=len(flanges), flanges=flanges,
                           matched_parts=checked, manifest_sha256=model.manifest_sha256,
                           pack_sha256=seal, audit_sha256=digests[pack.AUDIT]))
    require(sum(r["matched_parts"] for r in result) == bench["part_count"], "抽样核验不完整")
    return result


if __name__ == "__main__":
    require(Path(sys.executable).resolve() == Path(r"E:\python3.12.0\python.exe").resolve(),
            "请使用指定的 Python 3.12 解释器")
    print(json.dumps(replay(), ensure_ascii=False, allow_nan=False))
