import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase
from django.urls import reverse

from deploy.guardian import collector as monitor


class PoliticaTests(SimpleTestCase):
    def test_rapl_trata_volta_e_amostras_invalidas(self):
        self.assertEqual(monitor.watts(98_000_000, 8_000_000, 100_000_000, 2), 5)
        for valor in (None, -1, 200_000_000):
            self.assertIsNone(monitor.watts(1, valor, 100_000_000, 2))
        self.assertIsNone(monitor.watts(1, 2, 100, 0))

    def test_economia_exige_estabilidade_e_reverte(self):
        policy = monitor.Policy()
        for i in range(3):
            policy.update(i * 30, set(), True)
        self.assertEqual(policy.interval, 90)
        policy.update(150, {"web"}, True)
        self.assertEqual(policy.interval, 30)
        for i in range(1, 7):
            policy.update(150 + i * 30, set(), True)
        self.assertEqual(policy.interval, 30)
        self.assertEqual(policy.events[0]["end"], 180)
        policy.update(800, set(), True)
        self.assertEqual(policy.interval, 90)
        policy.update(890, set(), False)
        self.assertEqual(policy.interval, 30)

    def test_incidentes_deduplicados_e_limitados(self):
        p = monitor.Policy()
        for i in range(100):
            p.update(1 + i, {"disk"}, True)
        self.assertEqual(len(p.events), 1)
        for i in range(100):
            p.update(101 + i, {"disk", "web"} if i % 2 else {"disk"}, True)
        self.assertLessEqual(len(p.events), 32)
        self.assertIn("disk", p.active)
        self.assertEqual(p.interval, 30)

    def test_alarme_de_tempo_encerra_apenas_coletor(self):
        import signal
        with patch.object(monitor.os, "_exit") as stop:
            monitor.expire(signal.SIGALRM, None)
            stop.assert_called_once_with(70)

    def test_sondas_nao_seguem_redirecionamento_inesperado(self):
        with patch.object(monitor.http.client, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 302
            response.getheader.return_value = "/login/?next=/secretaria/"
            self.assertTrue(monitor.probe("web", "/", 302))
            response.getheader.return_value = "/erro/"
            self.assertFalse(monitor.probe("web", "/", 302))
            client.return_value.request.side_effect = TimeoutError
            self.assertFalse(monitor.probe("web", "/", 302))
            self.assertEqual(client.return_value.close.call_count, 3)

    def test_historico_preservado_e_fechado_apos_reinicio(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "events.json"
            p = monitor.Policy()
            self.assertTrue(p.update(100, {"gateway"}, False))
            monitor.publish(path, {"events": p.events})
            q = monitor.Policy(monitor.load(path)["events"])
            self.assertFalse(q.update(150, {"gateway"}, True))
            self.assertTrue(q.update(180, set(), True))
            self.assertEqual(q.events, [dict(key="gateway", start=100, end=180)])


    def test_smart_sem_segredos(self):
        raw = {"serial_number": "segredo", "smart_status": {"passed": True},
               "ata_smart_attributes": {"table": [{"id": 197, "raw": {"value": 2}}]}}
        data = monitor.smart_summary(raw, 50)
        self.assertNotIn("segredo", json.dumps(data))
        self.assertEqual(data["attrs"]["197"], 2)
        self.assertTrue(data["warning"])
        self.assertRaises(ValueError, monitor.smart_summary, {}, 0)


class GuardianTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin-ficticio")
        self.url = reverse("guardian")

    def test_restrito_antes_de_ler_dados(self):
        with patch("usuarioSec.guardian.snapshot") as read:
            self.assertEqual(self.client.get(self.url).status_code, 302)
            self.client.force_login(get_user_model().objects.create_user("comum", is_staff=True))
            self.assertEqual(self.client.get(self.url).status_code, 403)
            read.assert_not_called()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_sem_dados_invalidos_ou_vencidos(self):
        self.client.force_login(self.admin)
        with TemporaryDirectory() as root:
            path = Path(root) / "state.json"
            with patch("usuarioSec.guardian.STATE", path):
                for content in ("{", "[]", '{"at":1,"power":123}', "x" * 70000):
                    path.write_text(content)
                    r = self.client.get(self.url)
                    self.assertContains(r, "Telemetria indisponível")
                    self.assertNotContains(r, "123 W")
                    self.assertIn("no-store", r["Cache-Control"])

