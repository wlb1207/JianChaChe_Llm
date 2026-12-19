"""Offline queue tests. Use temporary E: fixtures, never touch WLB or real results."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "LlmWpfPrototype/Research/Storage"))
import archive_results as archive
import archive_catalog as lookup
import ntfs_archive as nt


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        temp = self.stack.enter_context(tempfile.TemporaryDirectory(dir=r"E:\ANSYS_APDL_Workspace\tmp"))
        self.root = Path(temp)
        self.path = self.root / "case"
        self.path.mkdir()
        self.state = self.root / "state"
        self.stack.enter_context(patch.multiple(lookup, HISTORY=self.state/"history", ORIGINS={"runs":self.root}))
        self.stack.enter_context(patch.multiple(archive, STATE=self.state, PENDING=self.state/"pending",
                                                DONE=self.state/"done", ROOTS=(self.root,)))
        self.stack.enter_context(patch.object(nt, "check_drives", side_effect=nt.UnsafeFile("WLB offline")))
        self.local = self.path / "truss_case.rst"
        self.log = self.path / "solver.out"
        self.log.write_text("ANSYS RUN COMPLETED\n", encoding="ascii")
        (self.path / "metrics.csv").write_text("name,value,unit\nsample,0,mm\n", encoding="ascii")
        self.binary(self.local)

    def binary(self, name, size=nt.MIN_BYTES, kind=12):
        with name.open("xb") as f:
            f.write(bytes.fromhex("6400000000000080") + kind.to_bytes(4, "little"))
            f.truncate(size)

    def submit(self):
        return archive.enqueue(self.path, "truss_case", "batch")

    def test_offline_preserves_local_queues_once(self):
        first = self.submit()
        self.assertEqual(first, self.submit())
        result = archive.process(first)
        self.assertEqual(result["pending"], 1)
        self.assertEqual(result["archived"], 0)
        self.assertIn("WLB offline", result["errors"])
        self.assertEqual(archive.process()["pending"], 1)
        with self.local.open("rb") as f:
            self.assertEqual(hashlib.file_digest(f, "sha256").hexdigest(), archive._json(first[0])["sha256"])
        self.assertFalse(self.local.is_symlink())
        self.assertEqual(self.local.stat().st_size, nt.MIN_BYTES)

    def test_verify_size_whitelist_and_job(self):
        for ext, kind in nt.FORMATS.items():
            if ext != ".rst":
                self.binary(self.local.with_suffix(ext), nt.MIN_BYTES-1, kind)
        for ext in (".db", ".json", ".mac", ".txt", ".sldprt", ".zip", ".log", ".csv"):
            self.binary(self.local.with_suffix(ext))
        self.binary(self.path / "other.rst")
        items = self.submit()
        self.assertEqual(len(items), 1)
        self.assertEqual(Path(archive._json(items[0])["source"]), self.local)

    def test_submit_distinguishes_case_from_unrelated_retry(self):
        (older,) = self.submit()
        newer = self.root / "newer"
        newer.mkdir()
        (newer / "solver.out").write_bytes(self.log.read_bytes())
        (newer / "metrics.csv").write_text("sample,1")
        with patch.object(nt, "check_drives"), patch.object(archive, "_retire",
                side_effect=lambda item: item.rename(archive.DONE / item.name)):
            result = archive.submit(newer, "truss_case", "batch")
        self.assertTrue((archive.DONE / older.name).is_file())
        self.assertEqual(result["archived"], 1)
        self.assertEqual((result["case_registered"], result["case_archived"], result["case_pending"]), (0, 0, 0))

    def test_submit_counts_local_offline_files_and_preserves_hash(self):
        self.binary(self.local.with_suffix(".full"), kind=4)
        for _ in range(2):
            result = archive.submit(self.path, "truss_case", "batch")
            self.assertEqual((result["case_registered"], result["case_archived"],
                              result["case_pending"], result["case_unconfirmed"]), (2, 0, 2, 0))
            self.assertEqual(result["pending"], 2)
            self.assertEqual(result["reason"], "offline")
        for rec in lookup.catalog()["items"]:
            self.assertTrue(lookup.verify(rec["id"])["verified"])

    def test_partially_processed_case_reports_only_its_own_pending_item(self):
        self.binary(self.local.with_suffix(".full"), kind=4)
        def fake_move(item):
            if archive._json(item)["source"].endswith(".full"):
                raise OSError("file still in use")
            item.rename(archive.DONE / item.name)
        with patch.object(nt, "check_drives"), patch.object(archive, "_retire", side_effect=fake_move):
            result = archive.submit(self.path, "truss_case", "batch")
        self.assertEqual((result["case_registered"], result["case_archived"],
                          result["case_pending"], result["case_unconfirmed"]), (2, 1, 1, 0))
        self.assertTrue(self.local.with_suffix(".full").is_file())

    def test_wrong_disk_never_accepted(self):
        # Wrong identifier for the E: test volume. No other drive is queried.
        with self.assertRaises(nt.UnsafeFile):
            nt.check_volume("E:\\", nt.VOLUME)
        with self.assertRaises(nt.UnsafeFile):
            nt.check_volume("E:\\", nt.SOURCE, "WLB")

    def test_solver_lock_aborts(self):
        self.local.with_suffix(".lock").touch()
        with self.assertRaises(nt.UnsafeFile):
            self.submit()
        self.assertEqual(list(archive.PENDING.iterdir()), [])

    def test_log_or_metrics_incomplete(self):
        for text in ("", "NOT RUN", "*** ERROR ***\nANSYS RUN COMPLETED\n",
                     "NUMBER OF ERROR MESSAGES ENCOUNTERED=  1\nANSYS RUN COMPLETED\n"):
            with self.subTest(text=text):
                self.log.write_text(text)
                with self.assertRaises(nt.UnsafeFile):
                    self.submit()
        self.log.write_text("ANSYS RUN COMPLETED")
        (self.path / "metrics.csv").write_bytes(b"")
        with self.assertRaises(nt.UnsafeFile):
            self.submit()

    def test_wrong_header_is_not_a_result(self):
        with self.local.open("r+b") as f:
            f.write(b"regular text")
        with self.assertRaises(nt.UnsafeFile):
            self.submit()

    def test_changed_source_does_not_consume_a_link(self):
        item = self.submit()[0]
        with self.local.open("ab") as f:
            f.write(b"x")
        with patch.object(nt, "check_drives"), patch.object(archive, "_reserve") as reserve:
            with self.assertRaises(nt.UnsafeFile):
                archive._retire(item)
            reserve.assert_not_called()
        self.assertTrue(item.exists())

    def test_no_traversal_or_redirected_destination(self):
        for job in ("../case", "x.y", "A\\B", "x:stream", "1", "a"*33):
            with self.assertRaises(nt.UnsafeFile):
                archive.enqueue(self.path, job, "batch")
        for folder in (self.root, self.root / ".." / self.root.name / "case", Path("C:/Temp"), Path("F:/case")):
            with self.assertRaises(nt.UnsafeFile):
                archive.enqueue(folder, "truss_case", "batch")
        with self.assertRaises(nt.UnsafeFile):
            archive._slot_path("../slot", ".rst")
        with self.assertRaises(nt.UnsafeFile):
            archive._slot_path("a"*32, ".db")

    def test_tampered_queue_record_rejected(self):
        item = self.submit()[0]
        rec = archive._json(item)
        rec["source"] = str(self.root / "unrelated.rst")
        item.write_text(json.dumps(rec))
        with self.assertRaises(nt.UnsafeFile):
            archive._retire(item)
        self.assertTrue(self.local.exists())

    def test_hard_link_or_alternate_stream_not_retired(self):
        alternate = self.path / "extra.rst"
        os.link(self.local, alternate)
        with self.assertRaises(nt.UnsafeFile):
            self.submit()
        alternate.unlink()
        Path(str(self.local) + ":test").write_text("preserve")
        with self.assertRaises(nt.UnsafeFile):
            nt._single_stream(self.local)
        with self.assertRaises(nt.UnsafeFile):
            self.submit()
        self.assertTrue(Path(str(self.local) + ":test").exists())

    def test_no_partial_retry_on_stale_modal_audit(self):
        (self.path / "truss_case.out").write_text("ANSYS RUN COMPLETED")
        (self.path / "apdl_audit.json").write_text(json.dumps(dict(ok=False, ansys_errors=2)))
        with self.assertRaises(nt.UnsafeFile):
            archive.enqueue(self.path, "truss_case", "parametric")

    def test_registration_rejects_incomplete_paired_receipt(self):
        paired = self.root / "v3_recheck" / ("c" * 32)
        paired.mkdir(parents=True)
        (paired / "case.out").write_text("ANSYS RUN COMPLETED")
        (paired / "checked.json").write_text(json.dumps(dict(op="solve", token=paired.name,
                                                            solves=1, steps=[1]*11)))
        with self.assertRaises(nt.UnsafeFile):
            archive.enqueue(paired, "checkfe", "paired")

    def test_offline_catalog_and_local_verification(self):
        (item,) = self.submit()
        result = archive.process([item])
        self.assertEqual(result["reason"], "offline")
        records = lookup.catalog()
        self.assertFalse(records["wlb"])
        self.assertEqual((records["skipped"], len(records["items"])), (0, 1))
        row = records["items"][0]
        self.assertTrue(row["pending"])
        self.assertEqual(row["target"], "")
        self.assertTrue(lookup.verify(row["id"])["verified"])
        with self.local.open("r+b") as f:
            f.seek(1024)
            f.write(b"changed")
        self.assertEqual(lookup.verify(row["id"]), dict(verified=False, reason="checksum"))
        with self.assertRaises(nt.UnsafeFile):
            lookup.verify(str(self.local))
        self.assertTrue(item.is_file())

    def test_offline_history_uses_only_index(self):
        self.submit()
        lookup.HISTORY.mkdir()
        batch = "History-20260130"
        record = dict(source=str(self.path / "historic.rst"), group="runs",
                      relative=str(Path(batch)/"runs"/"case"/"historic.rst"),
                      mtime_ns=1_800_000_000_000_000_000, bytes=nt.MIN_BYTES, sha256="a"*64)
        doc = dict(schema=1, batch=batch, items=[record], volume=nt.VOLUME, planned=5, digest=lookup.digest([record]))
        idx = lookup.HISTORY / (batch + ".json")
        archive._save(idx, doc)
        view = lookup.catalog()
        self.assertEqual((view["unfinished"], view["skipped"], len(view["items"])), (4, 0, 2))
        item = next(r for r in view["items"] if not r["pending"])
        self.assertEqual(lookup.verify(item["id"]), dict(verified=False, reason="offline"))
        self.assertTrue(item["target"].startswith("F:\\ANSYS_Archive\\History-"))
        record["sha256"] = "b" * 64
        archive._save(idx, doc, replace=True)
        self.assertEqual(lookup.catalog()["skipped"], 1)
        record["relative"] = r"..\somewhere\historic.rst"
        doc["digest"] = lookup.digest([record])
        archive._save(idx, doc, replace=True)
        self.assertEqual(lookup.catalog()["skipped"], 1)
        self.assertFalse(Path(record["source"]).exists())

    def test_retry_rotates_blocked_receipt(self):
        import time
        (first,) = self.submit()
        self.binary(self.local.with_suffix(".full"), kind=4)
        second = next(k for k in self.submit() if k != first)
        earlier = time.time() - 5
        os.utime(first, (earlier, earlier))
        # Keep both fixture timestamps strictly before the retry. On Windows
        # a fresh receipt and utime(now) can otherwise share one clock tick.
        os.utime(second, (earlier+1, earlier+1))
        self.assertLess(first.stat().st_mtime_ns, second.stat().st_mtime_ns)
        attempts = []
        def blocked(item):
            attempts.append(item)
            raise nt.UnsafeFile("blocked")
        with patch.object(nt, "check_drives"), patch.object(archive, "_retire", side_effect=blocked):
            for _ in range(2):
                result = archive.process([])
                self.assertEqual(result["pending"], 2)
                self.assertEqual(result["reason"], "review")
        self.assertEqual(attempts, [first, second])
        self.assertTrue(self.local.is_file() and first.exists() and second.exists())

    def test_malformed_receipt_does_not_hide_other_files(self):
        self.submit()
        (archive.PENDING / "bad.json").write_text("{")
        result = lookup.catalog()
        self.assertEqual((len(result["items"]), result["skipped"]), (1, 1))
        with self.assertRaises(nt.UnsafeFile):
            lookup.verify("0"*64)

    def test_repeated_submission_skips_unregistered_results(self):
        other = self.root / "another"
        other.mkdir()
        with self.assertRaises(nt.UnsafeFile):
            archive.enqueue(other, "unregistered", "batch")
        self.assertFalse(list(archive.PENDING.glob("*.json")))

    def transaction_fixture(self):
        # Same NTFS operations on disposable E: files, no links or user permissions needed.
        self.stack.enter_context(patch.object(nt, "check_drives"))
        self.stack.enter_context(patch.object(nt, "ARCHIVE", self.root / "archive"))
        target = nt.ARCHIVE / self.local.name
        target.parent.mkdir()
        shutil.copyfile(self.local, target)
        st = self.local.stat()
        os.utime(target, ns=(st.st_mtime_ns, st.st_mtime_ns))
        identity = st.st_ino, st.st_size, st.st_mtime_ns
        backup = self.local.with_name(self.local.name + ".wlb-original")
        return target, backup, nt._disk_hash(self.local, st.st_size), identity

    def test_recover_interrupted_rename_preserves_the_original(self):
        target, backup, sha, identity = self.transaction_fixture()
        self.local.rename(backup)  # E: original renamed; link not published yet
        with self.assertRaises(nt.UnsafeFile):
            nt.publish(self.local, target, self.root / "missing.link", sha, identity)
        self.assertFalse(backup.exists())
        self.assertEqual(self.local.stat().st_ino, identity[0])
        self.assertEqual(nt._disk_hash(self.local, identity[1]), sha)

    def test_recovery_never_overwrites_a_new_run(self):
        target, backup, sha, identity = self.transaction_fixture()
        self.local.rename(backup)
        self.local.write_bytes(b"unrelated new run")
        with self.assertRaises(nt.UnsafeFile):
            nt.publish(self.local, target, self.root / "missing.link", sha, identity)
        self.assertEqual(self.local.read_bytes(), b"unrelated new run")
        self.assertEqual(nt._disk_hash(backup, identity[1]), sha)

    def test_corrupt_copy_stops_before_switch(self):
        target, backup, sha, identity = self.transaction_fixture()
        with target.open("r+b") as f:
            f.seek(identity[1] // 2)
            f.write(b"different")
        os.utime(target, ns=(identity[2], identity[2]))
        # Substitute the target itself for the pre-created link. File reads and
        # checksums are real. No rename should be attempted for the corrupt file.
        with patch.object(nt, "confirm_link"), patch.object(Path, "rename") as rename:
            with self.assertRaisesRegex(nt.UnsafeFile, "SHA-256 mismatch"):
                nt.publish(self.local, target, target, sha, identity)
            rename.assert_not_called()
        self.assertFalse(backup.exists())
        self.assertEqual(nt._disk_hash(self.local, identity[1]), sha)

    def test_failed_link_installation_rolls_back_real_rename(self):
        target, backup, sha, identity = self.transaction_fixture()
        rename = Path.rename
        def fail_install(path, dest):
            if path == target:
                self.assertTrue(backup.is_file())
                self.assertFalse(self.local.exists())
                raise PermissionError("injected link failure")
            return rename(path, dest)
        with patch.object(nt, "confirm_link"), patch.object(Path, "rename", fail_install):
            with self.assertRaisesRegex(PermissionError, "injected link failure"):
                nt.publish(self.local, target, target, sha, identity)
        self.assertFalse(backup.exists())
        self.assertEqual(self.local.stat().st_ino, identity[0])
        self.assertEqual(nt._disk_hash(self.local, identity[1]), sha)

    def test_disk_full_preserves_queued_result(self):
        (item,) = self.submit()
        rec = archive._json(item)
        slot = "b" * 32
        target = self.root / "blobs" / slot[:2] / (slot + ".rst")
        with patch.object(nt, "check_drives"), patch.object(nt, "confirm_link"), \
                patch.multiple(archive, BLOBS=self.root / "blobs", REGISTRY=self.root / "registry"), \
                patch.object(archive, "_reserve", return_value=target), \
                patch.object(shutil, "disk_usage") as space, patch.object(nt, "synced_copy") as copy:
            space.return_value.free = rec["bytes"]
            result = archive.process()
            copy.assert_not_called()
        self.assertEqual((result["reason"], result["archived"], result["pending"]), ("space", 0, 1))
        self.assertFalse(target.exists())
        self.assertEqual(archive._json(item)["slot"], slot)
        self.assertEqual(nt._disk_hash(self.local, rec["bytes"]), rec["sha256"])

    def test_direct_read_has_same_digest(self):
        with self.local.open("rb") as f:
            self.assertEqual(nt._disk_hash(self.local, self.local.stat().st_size), nt.fingerprint(f))


if __name__ == "__main__":
    unittest.main(verbosity=2)
