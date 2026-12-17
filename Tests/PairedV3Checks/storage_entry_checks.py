"""Offline v3 launch-site checks. Never start MAPDL or use the real archive queue."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import ast
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "LlmWpfPrototype"
STUDIES = REPO / "ThesisExperiments"
STORAGE = APP / "Research/Storage"
sys.path[:0] = [str(STORAGE), str(STUDIES / "Ch3_ConstraintTransition"), str(STUDIES / "Ch3_ExtendedVV")]
import archive_results as queue
import ntfs_archive as nt
import solver_storage as storage
import run_ch3_constraint_transition as study
import run_ch3_extended_vv as vv
import render_ch3_m2_walkway_contours as plots


ENGINE = re.compile(r"ANSYS_EXE|MAPDL_RUNNER|(?:ansys\d*|mapdl)\.exe|mapdl_runner\.py|launch_mapdl", re.I)
PAIRED = APP / "Research/Paired/Solver/recheck.py"
BATCH = APP / "Services/Simulation/ApdlBatchRunner.cs"


def direct_entry(path, source):
    """Heuristic for common direct launches, not a substitute for reviewing new wrappers."""
    if not ENGINE.search(source):
        return False
    if path.suffix == ".py":
        tree = ast.parse(source)
        commands = set()

        def uses_engine(expr):
            return ENGINE.search(ast.unparse(expr)) or any(
                isinstance(n, ast.Name) and n.id in commands for n in ast.walk(expr))

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and uses_engine(node.value):
                commands.update(n.id for n in node.targets if isinstance(n, ast.Name))
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            name = ast.unparse(call.func).rsplit(".", 1)[-1]
            if name == "launch_mapdl":
                return True
            if name not in {"run", "Popen", "check_output", "check_call", "call", "system"}:
                continue
            # A module can configure ANSYS but use subprocess only for a separate CAD tool.
            if uses_engine(call):
                return True
        return False
    return bool(re.search(r"(?<!\w)-b\b|mapdl_runner\.py", source)
                and re.search(r"\.Start\(|Start-Process|^\s*&\s*", source, re.M))


class EntryChecks(unittest.TestCase):
    def test_detects_unregistered_launch_patterns(self):
        for suffix, sample in [
            (".py", 'subprocess.run([str(ANSYS_EXE), "-b"])'),
            (".py", 'from ansys.mapdl.core import launch_mapdl\nlaunch_mapdl()'),
            (".py", 'subprocess.Popen([python, MAPDL_RUNNER, "run"])'),
            (".py", 'exe = "ansys.exe"\ncmd = [exe, "-b"]\nsubprocess.run(cmd)'),
            (".cs", 'Process.Start("ANSYS180.exe", "-b -i case.inp");'),
            (".ps1", '& "ansys.exe" -b -i case.inp'),
        ]:
            with self.subTest(sample=sample):
                self.assertTrue(direct_entry(Path("new" + suffix), sample))
        self.assertFalse(direct_entry(Path("manual.cs"), 'Process.Start("ANSYS.exe", "-g");'))
        self.assertFalse(direct_entry(Path("cad.py"),
            'runtime = "ANSYS.exe"\nrun_parametric_apdl(params)\nsubprocess.run([python, "-B", "cad.py"])'))

    def test_direct_solver_inventory(self):
        # A new direct launcher needs an explicit review and a corresponding test.
        known = {PAIRED, BATCH, Path(study.__file__), Path(vv.__file__), Path(plots.__file__),
                 STUDIES / "Ch5_CrossSectionDesign/build_parametric_apdl.py",
                 STUDIES / "Ch5_CrossSectionDesign/joint_footprint.py"}
        found = set()
        for root in (APP, STUDIES):
            for directory, dirs, names in os.walk(root):
                dirs[:] = [d for d in dirs if d not in {"obj", "bin", ".venv", ".git", "__pycache__"}
                           and not os.path.isjunction(Path(directory) / d)]
                for name in names:
                    path = Path(directory) / name
                    if path.suffix in {".cs", ".py", ".ps1"} and direct_entry(path, path.read_text("utf-8-sig")):
                        found.add(path)
        self.assertSetEqual(found, known, "Check new MAPDL jobs against Research/Storage/README.md")
        for path in known - {PAIRED, BATCH}:
            tree = ast.parse(path.read_text("utf-8-sig"))
            calls = {ast.unparse(c.func) for c in ast.walk(tree) if isinstance(c, ast.Call)}
            self.assertIn("archive_completed_results", calls, path)
            if "Ch3_" in str(path):
                self.assertIn("new_batch_directory", calls, path)
                self.assertIn("solver_environment", calls, path)
                self.assertFalse(any(c.endswith((".unlink", ".rmtree")) for c in calls), path)

    def test_status_reports_storage_policy_with_wlb_disconnected(self):
        with tempfile.TemporaryDirectory(dir=queue.WORKSPACE / "tmp") as d:
            root = Path(d)
            with (patch.multiple(queue, STATE=root, PENDING=root / "pending", DONE=root / "done"),
                  patch.object(nt, "check_drives", side_effect=nt.UnsafeFile("offline")),
                  patch.object(queue, "process") as retry, patch.object(sys, "argv", ["archive_results.py", "--status"])):
                report = queue.main()
                retry.assert_not_called()
        self.assertFalse(report["wlb"])
        self.assertEqual(report["runs"], str(queue.WORKSPACE / "runs"))
        self.assertEqual(report["archive"], r"F:\ANSYS_Archive\Auto")
        self.assertEqual(report["minimum_mib"], 16)
        self.assertEqual(set(report["formats"]), {".rst", ".mode", ".full", ".esav", ".emat", ".r001"})

    def test_host_submits_after_verification(self):
        for path, verification, kind in [
            (BATCH, "await ReadMetricsAsync(", "batch"),
            (APP / "Research/Paired/LocalMapdl.cs", "=VerifyReceipt(", "paired"),
        ]:
            code = path.read_text("utf-8-sig")
            self.assertLess(code.index("WaitForExitAsync("), code.index(verification))
            self.assertRegex(code[code.index(verification):],
                             rf'SolverResultArchive\.SubmitAsync\([^;]*"{kind}"\)')


class OfflineEntryTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=queue.WORKSPACE / "tmp")))
        self.runs, state = root / "runs", root / "state"
        stack.enter_context(patch.multiple(queue, RUNS=self.runs, ROOTS=(self.runs,), STATE=state,
                                           PENDING=state/"pending", DONE=state/"done"))
        stack.enter_context(patch.object(nt, "check_drives", side_effect=nt.UnsafeFile("offline")))
        stack.enter_context(patch.multiple(study, RUNS_ROOT=self.runs / "cases", render_apdl=lambda *_: "! test"))
        stack.enter_context(patch.multiple(vv, RUNS_ROOT=self.runs / "extended", make_case_apdl=lambda *_: "! test"))
        template = root / "template.inp"
        template.write_text("! test", encoding="ascii")
        stack.enter_context(patch.multiple(plots, PLOT_RUNS_ROOT=self.runs / "plots", OUT_RAW_DIR=root / "png",
            TEMPLATE_PATH=template, make_case_apdl=lambda *_: "! Optional 12-Mode Constrained / Prestressed Modal Analysis"))
        self.output = stack.enter_context(redirect_stderr(io.StringIO()))
        stack.enter_context(redirect_stdout(io.StringIO()))
        self.launch = stack.enter_context(patch.object(subprocess, "run", side_effect=self.fake_process))
        self.dirs, self.replies = [], []
        self.error = False
        self.extended = True

    def fake_process(self, args, *, cwd, env, **kwargs):
        folder = Path(cwd)
        self.assertIn(self.runs, folder.parents)
        if "--submit" in args:
            self.assertEqual(args[1:6], ["-I", "-B", "-S", "-X", "utf8"])
            self.assertEqual(args[6:], [str(storage.SCRIPT), "--submit", str(folder), "truss_case", "batch"])
            self.assertEqual(set(env), {"SystemRoot", "TEMP", "TMP"})
            reply = queue.submit(folder, *args[-2:])
            self.replies.append(reply)
            return subprocess.CompletedProcess(args, 2, json.dumps(reply), "")
        self.assertIn("-b", args)
        self.assertEqual(Path(args[args.index("-o") + 1]), folder / "solver.out")
        for key in ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_TMP_DIR", "ANSYS_SCRATCH"):
            self.assertEqual(Path(env[key]), folder / "_tmp")
            self.assertTrue(Path(env[key]).is_dir())
        self.dirs.append(folder)
        (folder / "metrics.csv").write_text("metric,value\nshell_elems,7021\n")
        if self.extended:
            (folder / "extended_vv_metrics.csv").write_text("metric,value\nblf_lc2_1,10\n")
        (folder / "solver.out").write_text("*** ERROR ***" if self.error else "ANSYS RUN COMPLETED\n")
        (folder / "truss_case000.png").write_bytes(b"test")
        (folder / "truss_case.db").write_bytes(b"preserve")
        with (folder / "truss_case.rst").open("xb") as fp:
            fp.write(bytes.fromhex("64000000000000800c000000"))
            fp.truncate(nt.MIN_BYTES)
        return subprocess.CompletedProcess(args, 1 if self.error else 0, "", "")

    def test_offline_three_entries_preserve_old_case_and_queue_only_raw_files(self):
        a, b = study.build_b1_cases()[0], vv.build_all_cases()[0]
        cases = [(study.RUNS_ROOT, a.case_id), (vv.RUNS_ROOT, b.case_id), (plots.PLOT_RUNS_ROOT, "M2_BASE")]
        old = [storage.new_batch_directory(root, name) for root, name in cases]
        for folder in old:
            (folder / "truss_case.rst").write_bytes(b"previous")
            (folder / "truss_case.lock").touch()
        study.run_single_case(a, "", 2)
        self.assertEqual(vv.run_one(b, "")["status"], "OK")
        self.assertEqual(len(plots.run_plot_job("M2_BASE", b, "! plot")), 1)
        self.assertEqual(len(self.dirs), 3)
        self.assertEqual(len(self.replies), 3)
        self.assertEqual(self.output.getvalue().count("WLB pending: 1"), 3)
        for prior, current, result in zip(old, self.dirs, self.replies, strict=True):
            self.assertNotEqual(prior, current)
            self.assertEqual((prior / "truss_case.rst").read_bytes(), b"previous")
            self.assertTrue((prior / "truss_case.lock").exists())
            self.assertEqual((current / "truss_case.db").read_bytes(), b"preserve")
            self.assertEqual((current / "truss_case.rst").stat().st_size, nt.MIN_BYTES)
            self.assertEqual((result["case_pending"], result["case_archived"], result["reason"]), (1, 0, "offline"))
        recorded = {Path(queue._json(p)["source"]) for p in queue.PENDING.glob("*.json")}
        self.assertEqual(recorded, {d / "truss_case.rst" for d in self.dirs})

    def test_failed_solves_leave_local_files_and_do_not_queue(self):
        self.error = True
        with self.assertRaises(RuntimeError):
            study.run_single_case(study.build_b1_cases()[0], "", 1)
        b = vv.build_all_cases()[0]
        self.assertEqual(vv.run_one(b, "")["status"], "FAIL")
        plots.run_plot_job("M2_BASE", b, "! plot")
        self.assertEqual(self.replies, [])
        self.assertEqual(len(self.dirs), 3)
        self.assertTrue(all((d / "truss_case.rst").exists() for d in self.dirs))

    def test_extended_cache_does_not_repeat_or_submit(self):
        b = vv.build_all_cases()[0]
        vv.run_one(b, "")
        count = self.launch.call_count
        self.assertEqual(vv.run_one(b, "")["elapsed_sec"], 0.0)
        self.assertEqual(self.launch.call_count, count)

    def test_missing_extended_metrics_not_successful(self):
        self.extended = False
        self.assertEqual(vv.run_one(vv.build_all_cases()[0], "")["status"], "FAIL")
        self.assertFalse(self.replies)

    def test_invalid_path_or_name_before_writing(self):
        for parent, name in [(self.runs.parent, "case"), (self.runs / "..", "case"),
                             (self.runs, "../case"), (self.runs, "NUL"), (self.runs, "x:tag")]:
            with self.assertRaises(nt.UnsafeFile):
                storage.new_batch_directory(parent, name)
        self.assertFalse(self.runs.exists())
        self.launch.assert_not_called()

    def test_partial_or_inconsistent_receipt_is_unconfirmed(self):
        folder = storage.new_batch_directory(self.runs, "valid")
        for report in ("{}", '{"case_pending":0}', "invalid",
                       '{"case_registered":1,"case_pending":0,"case_archived":0,"case_unconfirmed":0}'):
            self.launch.side_effect = None
            self.launch.return_value = subprocess.CompletedProcess([], 0, report, "")
            result = storage.archive_completed_results(folder, "truss_case", "batch")
            self.assertEqual(result["reason"], "unconfirmed")
        self.assertFalse(self.dirs)


if __name__ == "__main__":
    unittest.main(verbosity=2)

