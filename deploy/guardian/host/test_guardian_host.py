from contextlib import closing
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import guardian as g
import energy
import snapshot


class GuardTests(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_budget_requires_confirmed_failure_and_cooldown(self):
        s = {}
        self.assertFalse(g.allowed(s, "web", "a", 100))
        self.assertFalse(g.allowed(s, "web", "a", 160))
        self.assertTrue(g.allowed(s, "web", "a", 220))
        self.assertFalse(g.allowed(s, "web", "a", 280))
        self.assertTrue(g.allowed(s, "web", "a", 1220))
        self.assertFalse(g.allowed(s, "web", "a", 2300))
        self.assertFalse(g.allowed(s, "web", "b", 2400))

    def test_no_admin_stop_oom_or_unrelated_projects(self):
        record = dict(status="exited", code=1, oom=False, project="emeca", service="web")
        self.assertTrue(g.failed("emeca-web-1", record))
        for override in (dict(code=0), dict(code=137), dict(code=143), dict(oom=True),
                         dict(status="running"), dict(status="paused"), dict(project="other")):
            self.assertFalse(g.failed("emeca-web-1", {**record, **override}))
        self.assertFalse(g.failed("other", record))

    def test_start_only_pinned_identity_after_recheck(self):
        key = "emeca-web-1"
        record = dict(status="exited", code=1, oom=False, project="emeca", service="web",
                      id="1"*64, finished="x")
        with mock.patch.object(g, "inspect", return_value={key: record}) as inspect, \
             mock.patch.object(g, "run", return_value="ok") as run:
            self.assertFalse(g.start(key, record, False))
            inspect.return_value = {key: {**record, "id": "2"*64}}
            self.assertFalse(g.start(key, record, True))
            run.assert_not_called()
            inspect.return_value = {key: record}
            self.assertTrue(g.start(key, record, True))
            run.assert_called_once_with("docker", "start", record["id"])

    def test_ssh_cloudflare_only_failed(self):
        with mock.patch.object(g, "run", return_value="active") as run:
            self.assertFalse(g.recover_unit("cloudflared.service"))
            self.assertFalse(g.recover_unit("other.service"))
            self.assertFalse(any("start" in x.args for x in run.call_args_list))
        with mock.patch.object(g, "run", side_effect=["failed", ""] ) as run:
            self.assertTrue(g.recover_unit("cloudflared.service"))
            run.assert_called_with("systemctl", "--no-block", "start", "cloudflared.service")

    def test_ups_unknown_and_battery(self):
        self.assertEqual(g.ups("OL"), "online")
        self.assertEqual(g.ups("OB DISCHRG"), "battery")
        self.assertEqual(g.ups("OB LB"), "critical")
        self.assertEqual(g.ups(""), "unknown")

    def test_queued_alarm_retries_and_resolves(self):
        with mock.patch.object(g, "send", return_value=False) as send:
            g.alert(self.root, {"web"}, 100)
            g.alert(self.root, {"web"}, 120)
            self.assertEqual(send.call_count, 1)
            send.return_value = True
            g.alert(self.root, set(), 1000)
            data = json.loads((self.root/"alerts.json").read_text())
            self.assertEqual(data["queue"], [])
            self.assertEqual(send.call_args.args[0]["resolved"], ["web"])

    def test_cpu_hysteresis_and_heat(self):
        s = {}
        for _ in range(3):
            profile = energy.select(s, 5, 44, False)
        self.assertEqual(profile, "ECO")
        self.assertEqual(energy.select(s, 90, 60, False), "PERFORMANCE")
        self.assertEqual(energy.select(s, 45, 60, False), "BALANCED")
        self.assertEqual(energy.select(s, 95, 72, True), "ECO")
        self.assertEqual(energy.select(s, 10, 85, False), "RESTORE")

    def test_atomic_rollback_and_manual_override(self):
        a, b = self.root/"a", self.root/"b"
        a.write_text("10")
        b.write_text("20")
        ledger = self.root/"tx"
        energy.apply(ledger, {a:"7", b:"8"})
        self.assertEqual(a.read_text(), "7")
        b.write_text("30")
        energy.restore(ledger)
        self.assertEqual(a.read_text(), "10")
        self.assertEqual(b.read_text(), "30")

    def test_failed_write_restores_previous_setting(self):
        a, b = self.root/"a", self.root/"b"
        a.write_text("10")
        b.write_text("20")
        def write(path, value):
            if path == b:
                raise OSError()
            path.write_text(value)
        with mock.patch.object(energy, "write", side_effect=write):
            with self.assertRaises(OSError):
                energy.apply(self.root/"tx", {a:"7", b:"8"})
        self.assertEqual(a.read_text(), "10")

    @mock.patch.object(snapshot.shutil, "disk_usage", return_value=mock.Mock(free=10*1024**3))
    def test_consistent_backup_and_dedup(self, disk):
        db = self.root/"data.sqlite3"
        with closing(sqlite3.connect(db)) as c:
            c.execute("pragma journal_mode=wal")
            c.execute("create table alunos(id integer primary key)")
            c.execute("insert into alunos values (10)")
            c.commit()
            media = self.root/"media"
            media.mkdir()
            (media/"a").write_text("arquivo fictício")
            target = self.root/"copies"
            self.assertEqual(snapshot.backup(db, media, target), "created")
            self.assertEqual(snapshot.backup(db, media, target), "unchanged")
            self.assertEqual(len(list(target.glob("*/manifest.json"))), 1)
            c.execute("insert into alunos values (11)")
            c.commit()
            self.assertEqual(snapshot.backup(db, media, target), "created")
            self.assertEqual(len(list(target.glob("*/manifest.json"))), 2)
            (media/"b").symlink_to(db)
            with self.assertRaises(ValueError):
                snapshot.backup(db, media, target)

    def test_fk_violation_blocks_backup(self):
        db = self.root/"issue"
        with closing(sqlite3.connect(db)) as c:
            c.executescript("create table p(id integer primary key); create table c(pid references p); insert into c values (1);")
        with self.assertRaises(ValueError):
            snapshot.backup(db, self.root/"media", self.root/"copies")

    def test_read_only_gate_for_unapproved_actions(self):
        self.assertFalse(g.failed("wa-akg-db", dict(status="exited", code=0, oom=False,
                                                    project="wa-akg", service="db")))
        with mock.patch.object(g, "run") as run:
            self.assertFalse(g.recover_unit("docker.service"))
            run.assert_not_called()

    def test_no_ssh_start_if_configuration_fails(self):
        with mock.patch.object(g, "run", side_effect=["failed", None]) as run:
            self.assertFalse(g.recover_unit("ssh.socket"))
            self.assertEqual(run.call_count, 2)

    def test_cpu_limits_for_four_policies(self):
        for i in range(4):
            cpu = self.root/f"policy{i}"
            cpu.mkdir()
            for name, value in {"scaling_governor":"schedutil", "scaling_max_freq":"3700000",
                                "scaling_min_freq":"800000"}.items():
                (cpu/name).write_text(value)
        ledger = self.root/"tx"
        with mock.patch.object(energy, "CPU", self.root):
            for mode, expected in (("ECO", "2500000"), ("BALANCED", "3300000"),
                                   ("PERFORMANCE", "3700000")):
                targets = energy.targets(mode, ledger)
                self.assertEqual(len(targets), 4)
                energy.apply(ledger, targets)
                self.assertEqual({p.read_text() for p in targets}, {expected})
            energy.restore(ledger)

    def test_usb_rejects_composite_and_hubs(self):
        usb = self.root/"1-2"
        usb.mkdir()
        (usb/"idVendor").write_text("abcd")
        (usb/"idProduct").write_text("1111")
        for n, code in enumerate(["0e", "09"]):
            interface = self.root/f"1-2:1.{n}"
            interface.mkdir()
            (interface/"bInterfaceClass").write_text(code)
            self.assertEqual(len(list(energy.usb_controls(["abcd:1111"], self.root))), 1-n)

    def test_boot_kernel_mismatch(self):
        (self.root/"grub").mkdir()
        (self.root/"grub/grub.cfg").write_text("ok")
        for name in ["vmlinuz-1", "initrd.img-2"]:
            (self.root/name).write_text("ok")
            (self.root/name.split("-")[0]).symlink_to(self.root/name)
        self.assertFalse(g.boot_ok(self.root))

    def test_docker_eco_and_restore_identity(self):
        key = "emeca-guardian-1"
        record = dict(id="1"*64, status="running", quota=100000000)
        records = {key:record}
        def update(*args):
            self.assertEqual(args[:3], ("docker","update","--cpus"))
            self.assertEqual(args[-1], record["id"])
            record["quota"] = int(float(args[3])*1e9)
            return "ok"
        ledger = self.root/"tx"
        with mock.patch.object(g, "run", side_effect=update), mock.patch.object(g, "inspect", return_value=records):
            self.assertTrue(g.docker_power(records, "ECO", ledger))
            self.assertEqual(record["quota"], 50000000)
            self.assertTrue(g.docker_power(records, "RESTORE", ledger))
            self.assertEqual(record["quota"], 100000000)

    def test_docker_stopped_does_not_block_host(self):
        with mock.patch.object(g, "RUNTIME", self.root), mock.patch.object(g, "DATA", self.root), \
                mock.patch.object(g, "ROOT", False), mock.patch.object(g, "profile", return_value=("ECO",40)), \
                mock.patch.object(g, "inspect", return_value={}), mock.patch.object(g, "send", return_value=False), \
                mock.patch.object(g, "check_host", return_value=({"docker.service"}, {}, "absent")):
            self.assertEqual(g.cycle({}), 0)
            self.assertIn("docker.service", json.loads((self.root/"state.json").read_text())["alerts"])

    def test_webhook_insecure_destination_refused(self):
        secret = self.root/"webhook"
        secret.write_text("http://example.invalid/test")
        secret.chmod(0o600)
        with mock.patch.object(g, "CONFIG", self.root), mock.patch.object(g.http.client, "HTTPSConnection") as conn:
            self.assertFalse(g.send({}))
            conn.assert_not_called()

    def test_grub_selection_only_validated_running_kernel(self):
        import boot
        cfg = """submenu 'Options' $menuentry_id_option 'gnulinux-advanced-aaaa' {
 menuentry 'Ubuntu' $menuentry_id_option 'gnulinux-7.0-generic-advanced-aaaa' {
 linux /vmlinuz-7.0-generic ro
 initrd /initrd.img-7.0-generic
 }
}"""
        self.assertEqual(boot.entry(cfg, "7.0-generic"),
                         "gnulinux-advanced-aaaa>gnulinux-7.0-generic-advanced-aaaa")
        for broken in [cfg+cfg, cfg.replace("initrd /", "wrong /"), cfg.replace("advanced-aaaa'", "advanced-zzzz'", 1)]:
            with self.assertRaises(ValueError):
                boot.entry(broken, "7.0-generic")

    def test_safety_during_active_cycle(self):
        import fcntl
        import threading
        with mock.patch.object(g, "RUNTIME", self.root), mock.patch.object(g, "DATA", self.root), \
                mock.patch.object(g.sys, "argv", ["guardian.py", "safety"]), \
                mock.patch.object(g, "restore") as rollback, (self.root/"lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            def finish():
                g.energy.store(self.root/"state.json", {"at":g.time.time()})
                fcntl.flock(lock, fcntl.LOCK_UN)
            worker = threading.Timer(0.08, finish)
            worker.start()
            try:
                self.assertEqual(g.main(), 0)
            finally:
                worker.join()
            rollback.assert_not_called()

    def test_safety_restores_expired_lease(self):
        with mock.patch.object(g, "RUNTIME", self.root), mock.patch.object(g, "DATA", self.root), \
                mock.patch.object(g.sys, "argv", ["guardian.py", "safety"]), \
                mock.patch.object(g, "restore") as rollback:
            g.energy.store(self.root/"state.json", {"at":g.time.time()-200})
            self.assertEqual(g.main(), 0)
            rollback.assert_called_once()

    def test_rate_limit_accepts_normal_timer_and_initial_start(self):
        import configparser
        import install
        for system in [False, True]:
            files = dict(install.units(Path("/opt/example"), system))
            for name, text in files.items():
                if not name.endswith(".timer"):
                    continue
                unit = configparser.ConfigParser()
                unit.read_string(files[name.replace(".timer", ".service")])
                timer = configparser.ConfigParser()
                timer.read_string(text)
                window = unit.getint("Unit", "StartLimitIntervalSec")
                burst = unit.getint("Unit", "StartLimitBurst")
                step = int(timer.get("Timer", "OnUnitInactiveSec").removesuffix("s"))
                delay = int(timer.get("Timer", "OnActiveSec").removesuffix("s"))
                retry = int(unit.get("Service", "RestartSec").removesuffix("s"))
                self.assertLess(burst * retry, window)
                starts = [0] + list(range(delay, 3600, step))
                self.assertLessEqual(max(sum(t-window < s <= t for s in starts)
                                         for t in starts), burst, name)

