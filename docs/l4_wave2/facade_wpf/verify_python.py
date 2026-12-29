"""Run the requested test modules in clean interpreters without shared import state."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
BUILD = ROOT / "LlmWpfPrototype/.build_out"
OUTPUT = BUILD / "audit/python"


def run_one(case):
    label = case.stem if case.stem != "test_cli" else "test_m2_vision_cli"
    result = OUTPUT / (label + ".xml")
    if result.exists():
        result.rename(OUTPUT / (label + "." + uuid4().hex + ".xml"))
    scratch = BUILD / "temp" / (label + "-" + uuid4().hex)
    args = [sys.executable, "-B", "-X", "utf8", "-m", "pytest",
            str(case), "-vv", "--tb=short", "-p", "no:cacheprovider", "--basetemp", str(scratch),
            "--junitxml", str(result)]
    if label == "test_l4_delivery":
        # The frozen package records resolved absolute paths even in its generated receipt.
        # A second CPython runtime mounts the real E: scratch folder at /out.
        args = ["node", str(Path(__file__).with_name("delivery_pytest.cjs"))]
    with (OUTPUT / (label + ".log")).open("w", encoding="utf-8") as log:
        rc = subprocess.run(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode
    row = dict(module=case.relative_to(ROOT).as_posix(), exit=rc,
               runtime="CPython 3.12 / Pyodide NODEFS" if args[0] == "node" else "CPython 3.12 / Windows")
    if result.is_file():
        info = ET.parse(result).find("testsuite")
        row.update({k: int(info.attrib[k]) for k in ("tests", "failures", "errors", "skipped")})
        row["seconds"] = float(info.attrib["time"])
    print(json.dumps(row), flush=True)
    return row


def main():
    if ROOT.drive.upper() != "E:" or BUILD.resolve().drive.upper() != "E:":
        raise ValueError("expected the E: development workspace")
    OUTPUT.mkdir(exist_ok=True, parents=True)
    temp = BUILD / "temp"
    temp.mkdir(exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(temp)
    os.environ.update(PYTHONPATH=str(BUILD / "pytest"), PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1",
                      OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                      MPLCONFIGDIR=str(BUILD / "mpl"), MPLBACKEND="Agg")
    cases = sorted(p for p in (ROOT / "IntelligentDesignEngine/tests").glob("test_*.py")
                   if p.stem.startswith(("test_m1_", "test_m2_", "test_m3_", "test_m4_", "test_l4_")))
    cases.extend((ROOT / "IntelligentDesignEngine/deep_span/m2_vision").glob("test_*.py"))
    if sys.argv[1:]:
        cases = [p for p in cases if p.stem in sys.argv[1:]]
    if not cases:
        raise ValueError("no matching checks")
    cases.sort(key=lambda p: p.stem not in ("test_m3_blind", "test_m2_core", "test_m4_facade"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(run_one, cases))
    if not sys.argv[1:]:
        (OUTPUT / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return int(any(row["exit"] or not row.get("tests")
                   or any(row[k] for k in ("failures", "errors", "skipped")) for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
