import os
import time
import tempfile
from pathlib import Path
from unittest import TestCase, mock

import guardian as g


class HostControlTests(TestCase):
    def test_systemd_read_only_view_but_host_writable(self):
        host = "17 4 252:0 / / rw,relatime - ext4 /dev/dm-0 rw,errors=remount-ro"
        self.assertTrue(g.host_rw(host, "252:0"))
        for line in ("", host.replace("rw,", "ro,", 1), host.replace(" rw,errors"," ro,errors"),
                     host.replace(" / / ", " / /other "), host.replace("252:0","252:2")):
            self.assertFalse(g.host_rw(line, "252:0"))
        self.assertFalse(g.host_rw(host+"\n"+host, "252:0"))

    def test_root_service_distinguishes_host_ro_from_sandbox(self):
        dev = os.stat("/").st_dev
        real = f"17 4 {os.major(dev)}:{os.minor(dev)} / / rw - ext4 /dev/root rw"
        with mock.patch.object(g, "ROOT", True), mock.patch.object(g.os,"statvfs") as stat, \
                mock.patch.object(Path,"read_text",return_value=real) as read:
            stat.return_value.f_flag = os.ST_RDONLY
            self.assertTrue(g.root_writable())
            read.side_effect = PermissionError()
            self.assertFalse(g.root_writable())
            with mock.patch.object(g, "ROOT", False):
                self.assertFalse(g.root_writable())

    def test_delegation_never_overrides_thermal_or_safety_limits(self):
        import delegate
        self.assertEqual(delegate.limit("BALANCED","ECO",45,False),"ECO")
        self.assertEqual(delegate.limit("ECO","PERFORMANCE",45,False),"PERFORMANCE")
        self.assertEqual(delegate.limit("BALANCED","PERFORMANCE",71,False),"ECO")
        self.assertEqual(delegate.limit("ECO","PERFORMANCE",45,True),"ECO")
        self.assertEqual(delegate.limit("RESTORE","PERFORMANCE",45,False),"RESTORE")
        self.assertEqual(delegate.limit("ECO","RESTORE",45,False),"RESTORE")

    def test_delegation_uses_only_recent_owned_empty_markers(self):
        import delegate
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            uid=os.getuid() or 1001
            with mock.patch.object(delegate.os, "getuid", return_value=uid):
                with self.assertRaises(ValueError):
                    delegate.request("shell", folder)
                if os.getuid()==0 or os.geteuid()==0:
                    self.skipTest("teste de propriedade usa uid comum")
                delegate.request("ECO", folder)
                now=time.time()
                self.assertEqual(delegate.read(uid,now,folder),"ECO")
                self.assertIsNone(delegate.read(uid+1,now,folder))
                self.assertIsNone(delegate.read(uid,now+181,folder))
                self.assertIsNone(delegate.read(0,now,folder))
                marker=next(folder.iterdir())
                marker.write_text("conteúdo inválido")
                self.assertIsNone(delegate.read(uid,time.time(),folder))
                marker.unlink()
                marker.symlink_to("/dev/null")
                self.assertIsNone(delegate.read(uid,time.time(),folder))

    def test_recovery_rejects_admin_stop_and_requires_proof(self):
        event="2026-12-15T07:28:00.000000000Z"
        r=dict(id="1"*64,finished=event,code=1,status="exited",oom=False,project="emeca",service="web")
        with mock.patch.object(g,"run") as run:
            run.return_value = "die"
            self.assertTrue(g.crash_evidence(r))
            for history in (None,"","stop\ndie","kill\ndie","oom\ndie","die\nstart","die\nstop"):
                run.return_value=history
                self.assertFalse(g.crash_evidence(r))

    def test_observed_running_after_start(self):
        key="emeca-web-1"
        original=dict(id="a"*64)
        with mock.patch.object(g,"inspect") as inspect:
            inspect.return_value={key:dict(id="b"*64,status="running",health="none")}
            self.assertFalse(g.recovered(key,original))
            inspect.return_value={key:dict(id="a"*64,status="running",health="unhealthy")}
            self.assertFalse(g.recovered(key,original))
            inspect.return_value={key:dict(id="a"*64,status="running",health="none")}
            self.assertTrue(g.recovered(key,original))

    def test_upgrade_preserves_options_and_rolls_back(self):
        import upgrade
        with tempfile.TemporaryDirectory() as tmp:
            code,config = Path(tmp)/"bin",Path(tmp)/"etc"
            for p in (code,config):
                p.mkdir(mode=0o700)
            (code/"guardian.py").write_bytes(b"previous")
            (config/"options.json").write_bytes(b'{"cpu": true, "recover": ["ssh.socket"]}')
            with mock.patch.object(upgrade,"OLD",upgrade.digest(b"previous")):
                with self.assertRaises(ValueError):
                    upgrade.migrate(code,config,0)
                upgrade.migrate(code,config,1000)
                upgrade.migrate(code,config,1000)
                import json
                opts=json.loads((config/"options.json").read_bytes())
                self.assertTrue(opts["cpu"])
                self.assertEqual(opts["recover"],["ssh.socket"])
                self.assertEqual(opts["delegate_uid"],1000)
                upgrade.migrate(code,config,1000,True)
                self.assertEqual((code/"guardian.py").read_bytes(),b"previous")
                self.assertNotIn("delegate_uid",json.loads((config/"options.json").read_bytes()))

    def test_all_controls_limited_to_emeca(self):
        from unittest.mock import patch
        records={key:dict(id="a"*64,project=project,service=service,status="exited",
                          finished="x",code=1,oom=False,restart="unless-stopped")
                 for key,(project,service) in g.SERVICES.items()}
        with tempfile.TemporaryDirectory() as tmp, patch.object(g,"ROOT",False), \
             patch.object(g,"RUNTIME",Path(tmp)), patch.object(g,"DATA",Path(tmp)), \
             patch.object(g,"CONFIG",Path(tmp)), patch.object(g,"inspect",return_value=records), \
             patch.object(g,"check_host",return_value=(set(),{}, "absent")), \
             patch.object(g,"profile",return_value=("ECO",37)), \
             patch.object(g,"crash_evidence",return_value=True), \
             patch.object(g,"start",return_value=True) as start, patch.object(g,"send",return_value=False):
            for i in range(4):
                g.cycle({"recover":list(records)})
            self.assertEqual([item.args[0] for item in start.call_args_list],
                             ["emeca-web-1","emeca-whatsapp-worker-1","emeca-guardian-1"])

