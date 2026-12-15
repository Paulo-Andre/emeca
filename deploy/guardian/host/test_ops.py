from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

import snapshot


class BackupTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.copies = self.base/"copies"
        self.media = self.base/"media"
        self.media.mkdir()
        (self.media/"document").write_bytes(b"fixture")
        self.db = self.base/"fixture.sqlite3"
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript("CREATE TABLE student(id INTEGER PRIMARY KEY); INSERT INTO student VALUES (1);")
        with mock.patch.object(snapshot.shutil, "disk_usage", return_value=SimpleNamespace(free=10*1024**3)):
            snapshot.backup(self.db, self.media, self.copies)
        self.folder = next(self.copies.glob("*/manifest.json")).parent

    def test_verification_only_reads_and_reopens_in_ram(self):
        before = {p:p.stat().st_mtime_ns for p in self.copies.rglob("*")}
        with mock.patch.object(snapshot, "database", side_effect=AssertionError):
            self.assertEqual(snapshot.verify_latest(self.copies), "verified")
        self.assertEqual(before, {p:p.stat().st_mtime_ns for p in self.copies.rglob("*")})

    def test_manifest_tampering_or_missing_media_fails(self):
        (self.folder/"media"/"document").write_text("changed")
        with self.assertRaises(ValueError):
            snapshot.verify_latest(self.copies)
        (self.folder/"manifest.json").write_text("{}")
        with self.assertRaises(ValueError):
            snapshot.verify_latest(self.copies)

    def test_no_following_backup_symlinks(self):
        db = self.folder/"school.sqlite3"
        db.unlink()
        db.symlink_to(self.db)
        with self.assertRaises(ValueError):
            snapshot.verify_latest(self.copies)

    def test_no_valid_copy(self):
        with self.assertRaises(ValueError):
            snapshot.verify_latest(self.media)


class PrivateOperationsTests(TestCase):
    def test_rejects_root_and_unapproved_control(self):
        import ops
        with mock.patch.object(os, "geteuid", return_value=0):
            with self.assertRaises(PermissionError):
                ops.operator()
        for argv in (["start"],["profile","shell"],["backup","other"],["verify","/etc"]):
            with self.assertRaises(ValueError):
                ops.execute(argv)

    def test_backup_does_not_trigger_recovery(self):
        import ops
        with mock.patch.object(ops.g,"cycle",side_effect=AssertionError), \
                mock.patch.object(ops.g,"inspect",return_value={"emeca-web-1":dict(
                    id="a"*64, project="emeca",service="web",status="running")}), \
                mock.patch.object(ops.g,"run",return_value="verified") as run:
            self.assertEqual(ops.backup("verify"), "verified")
            self.assertEqual(run.call_args.args, ("docker","exec","-i","a"*64,"python","-B","-","verify"))

    def test_refuses_unavailable_or_unrelated_target(self):
        import ops
        for state, project in (("paused","emeca"),("running","other")):
            with mock.patch.object(ops.g,"inspect",return_value={"emeca-web-1":dict(
                    id="b"*64, project=project,service="web",status=state)}), \
                    mock.patch.object(ops.g,"run",side_effect=AssertionError):
                with self.assertRaises(RuntimeError):
                    ops.backup("verify")

    def test_no_power_change_when_stale(self):
        import ops
        with mock.patch.object(ops, "state",return_value={"at": 0}), \
                mock.patch.object(ops.delegate, "request") as request:
            with self.assertRaises(RuntimeError):
                ops.execute(["profile","PERFORMANCE"])
            request.assert_not_called()

