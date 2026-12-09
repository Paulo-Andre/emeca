import gzip
import sqlite3
import tempfile
import unittest
from pathlib import Path
from limpar_midias_antigas import limpar


class LimpezaMidiasAntigasTests(unittest.TestCase):
    def test_exclui_apenas_arquivo_antigo_sem_referencia(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "media"
            root.mkdir()
            for name in ("qa-old-free.jpg", "qa-old-mysql.pdf", "qa-old-school.pdf", "qa-new-free.jpg", "unknown.jpg"):
                (root / name).write_bytes(b"abc")
            (root / "qa-old-symlink").symlink_to(root / "unknown.jpg")
            (root / "qa-old-dir").mkdir()
            dump = base / "wa.sql.gz"
            with gzip.open(dump, "wb") as f:
                f.write(b"INSERT INTO fixture VALUES ('/api/media/qa-old-mysql.pdf');")
            sqlite = base / "school.sqlite3"
            with sqlite3.connect(sqlite) as c:
                c.execute("CREATE TABLE fixture (v BLOB)")
                c.execute("INSERT INTO fixture VALUES (?)", (b"qa-old-school.pdf",))
            self.assertEqual(limpar(root, dump, sqlite, "qa-old"), (1, 3, 2))
            self.assertFalse((root / "qa-old-free.jpg").exists())
            for name in ("qa-old-mysql.pdf", "qa-old-school.pdf", "qa-new-free.jpg", "unknown.jpg", "qa-old-symlink", "qa-old-dir"):
                self.assertTrue((root / name).exists(), name)

    def test_snapshot_invalido_nao_apaga(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            f = base / "qa-old-media.jpg"
            f.write_bytes(b"test")
            bad = base / "bad.gz"
            bad.write_bytes(b"not gzip")
            with self.assertRaises((OSError, ValueError)):
                limpar(base, bad, base / "missing.sqlite3", "qa-old")
            self.assertTrue(f.exists())
