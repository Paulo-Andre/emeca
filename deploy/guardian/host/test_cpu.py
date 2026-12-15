import errno
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import energy


class CpuTests(TestCase):
    def test_deferred_frequency_update_does_not_trigger_rollback(self):
        path = mock.Mock()
        path.read_text.side_effect = ["3700000", "3700000", "3700000", "2500000", "2500000"]
        energy.write(path, "2500000")
        path.write_text.assert_called_once_with("2500000")
        self.assertEqual(path.read_text.call_count, 5)

    def test_unchanged_after_timeout_requests_original_and_confirms(self):
        path = mock.Mock()
        path.read_text.return_value = "3700000"
        with mock.patch.object(energy, "SETTLE", 0.04, create=True):
            with self.assertRaises(OSError) as error:
                energy.write(path, "2500000")
        self.assertEqual(error.exception.errno, errno.ETIMEDOUT)
        self.assertEqual(path.write_text.call_args_list, [mock.call("2500000"), mock.call("3700000")])
        self.assertGreaterEqual(path.read_text.call_count, 4)

    def test_concurrent_manual_change_is_preserved(self):
        path = mock.Mock()
        path.read_text.side_effect = ["3700000", "3200000"]
        with self.assertRaises(OSError) as error:
            energy.write(path, "2500000")
        self.assertEqual(error.exception.errno, errno.EBUSY)
        path.write_text.assert_called_once_with("2500000")

    def test_readonly_error_does_not_log_path(self):
        path = mock.Mock()
        path.read_text.return_value = "3700000"
        path.write_text.side_effect = OSError(errno.EROFS, "private-path")
        with mock.patch("builtins.print") as log, self.assertRaises(OSError):
            energy.write(path, "2500000")
        self.assertIn("30", str(log.call_args))
        self.assertNotIn("private-path", str(log.call_args))

class UpgradeTests(TestCase):
    def setUp(self):
        import upgrade_cpu as up
        self.up = up
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for file in up.PINS:
            (self.root/file).write_bytes((up.SOURCE/file).read_bytes())
        (self.root/"options.json").write_text('{"cpu":true,"delegate_uid":1010}')
        (self.root/"energy.py").write_bytes(b"before")
        for path in self.root.iterdir():
            path.chmod(0o600)
        patch = mock.patch.object(up, "OLD", up.digest(b"before"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_private_install_idempotent_and_rollback(self):
        for _ in range(2):
            self.up.migrate(self.root, self.root, 1010)
            self.assertEqual(self.up.digest((self.root/"energy.py").read_bytes()), self.up.NEW)
        self.up.migrate(self.root, self.root, 1010, True)
        self.assertEqual((self.root/"energy.py").read_bytes(), b"before")

    def test_deny_wrong_delegate_and_unexpected_local_code(self):
        with self.assertRaises(PermissionError):
            self.up.migrate(self.root, self.root, 1011)
        (self.root/"energy.py").write_bytes(b"edited")
        with self.assertRaises(ValueError):
            self.up.migrate(self.root, self.root, 1010)
        self.assertFalse((self.root/"energy.pre75").exists())

    def test_deny_symlink_or_modified_rollback(self):
        saved = self.root/"energy.pre75"
        saved.symlink_to(self.root/"missing")
        with self.assertRaises(PermissionError):
            self.up.migrate(self.root, self.root, 1010)
        saved.unlink()
        self.up.migrate(self.root, self.root, 1010)
        saved.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.up.migrate(self.root, self.root, 1010, True)
        self.assertEqual(self.up.digest((self.root/"energy.py").read_bytes()), self.up.NEW)

