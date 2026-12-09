"""Regressões do instalador; sem Docker, banco ou dados de produção."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

DEPLOY = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("recuperar", DEPLOY / "recuperar_limpeza_wa_em_lotes.py")
recuperar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recuperar)

class PreflightTests(unittest.TestCase):
    def test_transacao_ativa_interrompe_antes_de_qualquer_contagem(self):
        with patch.object(recuperar, "db", return_value="1") as db, patch.object(recuperar, "django") as django:
            with self.assertRaisesRegex(RuntimeError, "transação"):
                recuperar.preflight(include_count=False)
            django.assert_not_called()
            self.assertEqual(db.call_count, 1)

    def test_instalacao_nao_conta_mensagens(self):
        state = {"sid":"qa-session", "pendente":True, "lotes":0, "banco":"sqlite"}
        with patch.object(recuperar, "django", return_value=state), patch.object(recuperar, "db", side_effect=["0","qa-dbid\tLOGGED_OUT","0"]) as db:
            self.assertEqual(recuperar.preflight(include_count=False), ("qa-session","qa-dbid",None))
            self.assertFalse(any("FROM Message" in c.args[0] for c in db.call_args_list))

    def test_instalador_exige_app_parado_e_backup_sem_exec(self):
        script = (DEPLOY / "instalar_limpeza_whatsapp.sh").read_text()
        self.assertIn("ps -a -q app", script)
        self.assertIn("WA-AKG antigo ainda está em execução", script)
        self.assertIn("docker cp wa-akg-app:/app/data -", script)
        self.assertIn("docker cp wa-akg-app:/app/uploads -", script)
        self.assertNotIn("docker exec wa-akg-app tar", script)
        self.assertNotIn('-f "$backup/wa-rollback.yml" up', script)
        self.assertEqual(script.count("preflight(include_count=False)"), 2)
