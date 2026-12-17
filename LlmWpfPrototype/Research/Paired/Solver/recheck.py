"""Local MAPDL repeat of a registered, immutable case. No path, APDL or shell input from the UI."""
from contextlib import contextmanager
from pathlib import Path
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

BASE = Path(r"E:\Codex\ChatGPT\main-code-20261215")
ROOT = BASE / "artifacts/host_design_20261217/v3_recheck"
TMP = BASE / "runtime/Temp"
LOCK = Path(r"E:\ANSYS_APDL_Workspace\runs\.shared_mapdl_execution.lock")
EXE = Path(r"E:\ANSYS_APDL_Workspace\tools\v180_flat_runtime_20261211\ANSYS.exe")
CASES = BASE / "outputs/桥检车_同桥改型验证/data/cases"
REFERENCE = Path(__file__).resolve().parents[1] / "Evidence/solver-reference.json"
REFERENCE_HASH = "eeb44e0ea171eb721e8a6fb0700c9a2f87145a681d2a80aca8e58ae35f0e9bc2"
SOLVER_HASH = "f203249df0a084497fe07a73a861f8078cf6e554c26f6f571dd5555f7480dbc0"
ECC = (2, 8, 9, 10)
DOFS = ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"]
STRUCTURAL = {11, 12, 112, 212, 18, 13, 113, 213, 21, 22, 23, 19, 14}


class ReviewError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise ReviewError(message)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def local(p):
    require(p.drive == "E:" and p == p.resolve(), "必须使用本机 E 盘的实际目录。")
    return p


def evidence(request):
    require(sys.flags.isolated and sys.flags.dont_write_bytecode, "需要独立 Python 进程。")
    require(set(request) == {"id", "study", "design", "group", "deck", "token", "op"}
            and type(request["id"]) is int and request["op"] in {"check", "solve"}
            and all(type(v) is str for k, v in request.items() if k != "id")
            and re.fullmatch("[0-9a-f]{32}", request["token"]), "任务参数不完整。")
    require(sha(local(REFERENCE)) == REFERENCE_HASH, "三维测点或计算登记变化。")
    car = json.loads(REFERENCE.read_bytes()).get(str(request["id"]))
    require(car and car["study"] == request["study"] and car["design"] == request["design"], "桥车实算登记不对应。")
    tag = request["group"]
    require(tag in car["jobs"] and request["deck"] == car["jobs"][tag]["deck"], "计算组别与输入摘要不对应。")
    deck = local(CASES / ("v" + str(request["id"])) / (tag + ".inp")).read_bytes()
    require(hashlib.sha256(deck).hexdigest() == request["deck"], "原实算命令流变化，已拒绝复算。")
    require(sha(local(EXE)) == SOLVER_HASH, "本机求解器版本与登记版本不同。")
    for k in ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH"):
        require(local(Path(os.environ[k])) == TMP, "临时文件必须保存在登记的 E 盘目录。")
    return car, deck


@contextmanager
def exclusive():
    # Cooperate with the existing simulator lock. Never stop a user's other solve.
    import msvcrt
    with local(LOCK).open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ReviewError("本机已有求解任务，请在它完成后重试。") from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def solve(request, body, folder):
    require(shutil.disk_usage(local(BASE)).free > 8 * 2**30, "E 盘剩余空间不足。")
    with exclusive(), tempfile.TemporaryDirectory(prefix="JCre_", dir=local(TMP), ignore_cleanup_errors=True) as name:
        work = local(Path(name))
        require(work.parent == TMP and str(work).isascii(), "求解器暂存目录有误。")
        inp = work / "case.inp"
        with inp.open("xb") as fh:
            fh.write(body)
        require(sha(inp) == request["deck"], "暂存输入有误。")
        env = dict(os.environ)
        for key in ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH"):
            env[key] = str(work)
        cmd = [str(EXE), "-b", "-p", "ansys", "-np", "2", "-dir", str(work), "-j", "checkfe",
               "-i", str(inp), "-o", str(work / "case.out")]
        with (folder / "exec.log").open("xb") as log:
            job = subprocess.run(cmd, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        for item in ("case.inp", "case.out", "checkfe.rst", "checkfe.err", "check.csv", "supports.csv",
                     "roof.csv", "wind_faces.csv", "stair_nodes.csv"):
            if (work / item).is_file():
                shutil.copyfile(work / item, folder / item)
        # Keep large generated companion files before the solver scratch directory
        # goes away. WPF still verifies the complete receipt before archiving.
        for ext in (".mode", ".full", ".esav", ".emat", ".r001"):
            binary = work / ("checkfe" + ext)
            if binary.is_file() and binary.stat().st_size >= 16 * 1024**2:
                shutil.copyfile(local(binary), folder / binary.name)
    require(job.returncode == 0 and sha(folder / "case.inp") == request["deck"], "ANSYS 进程或输入核验失败。")
    text = (folder / "case.out").read_text("ascii", errors="ignore")
    require("ANSYS RUN COMPLETED" in text and all(
        re.findall(r"NUMBER OF " + t + r"\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)", text, re.I) == ["0"]
        for t in ("ERROR", "WARNING")), "求解器未正常完成，或存在错误或警告。")


def rows(folder, name):
    with (folder / name).open(encoding="ascii", newline="") as f:
        return [list(map(float, r)) for r in csv.reader(f)]


def take(keys, wanted):
    import numpy as np
    ix = np.searchsorted(keys, wanted)
    require((ix < len(keys)).all() and np.array_equal(keys[ix], wanted), "结果集中缺少节点或单元。")
    return ix


def stations(geometry, mesh, beams):
    import numpy as np
    ends = beams[beams[:, 3] == 14, 10:12]
    xyz = mesh.nodes[take(mesh.nnum, ends)]
    posts = []
    for post in geometry["posts"]:
        axis = np.abs(xyz[:, :, (0, 2)] - np.asarray(post["axis"]))
        lower, upper = post["bounds"][1]
        mask = ((axis.max(axis=(1, 2)) < 0.05) & (xyz[:, :, 1].min(axis=1) >= lower - 0.05)
                & (xyz[:, :, 1].max(axis=1) <= upper + 0.05) & (np.abs(xyz[:, 0, 1] - xyz[:, 1, 1]) > 1))
        require(mask.sum() > 5, "内柱截面或测点不对应。")
        nodes = np.unique(ends[mask])
        posts.append((post, geometry["edge"][post["side"]], nodes, mesh.nodes[take(mesh.nnum, nodes)]))
    all_ids = [int(n) for _, _, keys, _ in posts for n in keys]
    require(len(posts) == 4 and len(set(all_ids)) == len(all_ids), "四根内柱测点不完整。")
    return posts


def clearance(posts, ids, u):
    # Measured upright faces, three offsets at each station and small rotations.
    # Do not infer the entire vehicle envelope or boarding path from these samples.
    gaps = []
    for post, edge, nodes, xyz in posts:
        hits = []
        sign = edge["sign"]
        for pos, disp in zip(xyz, u[take(ids, nodes)], strict=True):
            ux, uy, _, rx, ry, rz = disp
            for dz in (-25.0, 0.0, 25.0):
                height = pos[1] - 483.0 + uy - rz * sign * 25.0 - rx * dz
                if edge["low"] <= height <= edge["high"]:
                    hits.append(float(post["static_mm"] + sign * (ux + ry * dz)))
        require(hits, "桥侧没有可用于本步净距的测点。")
        gaps.append(min(hits))
    return min(gaps)


def extract(car, request, folder):
    import numpy as np
    from ansys.mapdl import reader
    rst = local(folder / "checkfe.rst")
    obj = reader.read_binary(str(rst))
    mesh = obj.mesh
    require(obj.nsets == 12 and np.array_equal(obj.time_values, np.arange(1, 13)), "工况序号有误。")
    raw = rows(folder, "check.csv")
    supports = rows(folder, "supports.csv")[:4]
    keys = [int(s[0]) for s in supports]
    require(len(raw) == 36 and len(set(keys)) == 4 and all(s[1] == 1 for s in supports)
            and np.allclose([s[2:] for s in supports], car["support"], atol=0.0001, rtol=0)
            and np.allclose(mesh.nodes[take(mesh.nnum, keys)], car["support"], atol=0.0001, rtol=0),
            "支点不一致。")
    beams = np.asarray([e for e in mesh.elem if e[1] == 1])
    nodes = np.unique(beams[:, 10:12])
    scope = set(STRUCTURAL)
    if request["id"] in (301, 302):
        require({23, 123} <= set(beams[:, 3]) and abs(obj.section_data[123][6] - 1100.0) < 1e-5,
                "过渡杆或腹杆截面不符。")
        scope.add(123)
    y = mesh.nodes[take(mesh.nnum, nodes), 1]
    low, high = car["window"]
    window = (y >= low - 1e-5) & (y <= high + 1e-5)
    elements = beams[np.isin(beams[:, 3], list(scope)), 8]
    posts = stations(car, mesh, beams)
    steps = []
    loads = car["jobs"][request["group"]]["load"]
    for i, (live, wind) in enumerate(loads):
        d, fy, fz = raw[i * 3:i * 3 + 3]
        ids, u = obj.nodal_solution(i)
        require(d[0] == fy[0] == fz[0] == i + 1 and list(obj.result_dof(i)) == DOFS and np.isfinite(u).all()
                and fz[-4:] == [1.0] * 4 and abs(d[1] - car["mass"]) < 0.001, "缺少正确的位移或质量数据。")
        disp = u[take(ids, nodes), :3]
        down = float(-disp[window, 1].min())
        norm = float(np.linalg.norm(disp, axis=1).max())
        eids, fields, _ = obj.element_solution_data(i, "EMS")
        vals = np.asarray([fields[j][[30, 31, 33, 35, 36, 38]] for j in take(eids, elements)])
        stress = float(np.abs(vals.reshape((-1, 2, 3))).sum(2).max())
        forces, nids, dofs = obj.nodal_reaction_forces(i)
        reactions = {(int(n), int(k)): float(v) for n, k, v in zip(nids, dofs, forces, strict=True)}
        err = max(abs(down + d[2]), abs(norm - d[3]), abs(stress - d[4]),
                  max(abs(reactions[node, direction] - line[j + 1]) for direction, line in ((2, fy), (3, fz))
                      for j, node in enumerate(keys)))
        balance = max(abs(sum(fy[1:5]) - live * 1000.0 - (0.0 if i == 4 else 9.80665 * d[1])),
                      abs(sum(fz[1:5]) + wind))
        require(err < 0.00002 and balance < 0.01, "二进制与原始提取不符，或反力未平衡。")
        steps.append(dict(lc=i + 1, mass=d[1], down=down, gap=clearance(posts, ids, u),
                          norm=norm, stress=stress, min_reaction=min(fy[1:5]), error=err, balance=balance))
    require(len(steps) == 12, "缺少结果步。")
    worst = max((r for r in steps if r["lc"] in ECC), key=lambda r: r["down"])
    tight = min(steps, key=lambda r: r["gap"])
    return dict(mass=steps[0]["mass"], down=worst["down"], gap=tight["gap"], lc_down=worst["lc"],
                lc_gap=tight["lc"], steps=steps, rst=sha(rst), log=sha(folder/"case.out"), csv=sha(folder/"check.csv"))


def main():
    req = json.loads(sys.stdin.buffer.read(2049).decode("utf8"))
    car, deck = evidence(req)
    if req["op"] == "check":
        return dict(ok=True, solves=0)
    folder = local(ROOT / req["token"])
    folder.mkdir(exist_ok=False, parents=True)
    started = time.monotonic()
    solve(req, deck, folder)
    values = extract(car, req, folder)
    result = dict(**req, **values, elapsed=round(time.monotonic() - started, 3), model_calls=0, solves=1,
                  engineering_release=False, executable_sha256=SOLVER_HASH, reference_sha256=REFERENCE_HASH)
    with (folder / "checked.json").open("x", encoding="utf8") as out:
        json.dump(result, out, indent=2, allow_nan=False)
    return dict(ok=True, token=req["token"], sha256=sha(folder/"checked.json"), solves=1)


if __name__ == "__main__":
    from contextlib import redirect_stdout
    import io
    try:
        with redirect_stdout(io.StringIO()):
            response = main()
    except ReviewError as exc:
        response = dict(ok=False, error=str(exc))
    except Exception as exc:
        response = dict(ok=False, error="请检查已登记的 E 盘求解器和研究资料，复算未完成。", kind=type(exc).__name__)
    print(json.dumps(response, ensure_ascii=True))
