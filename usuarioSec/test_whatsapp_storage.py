from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from .access_control import GRUPO_WHATSAPP


from .whatsapp_storage import PAGE_SIZE, CACHE_SECONDS, RETENTION_HOURS, merge_page, parse_cursor

class StoragePolicyTests(SimpleTestCase):
    def row(self, n, timestamp="2026-01-01T00:00:00.000Z"):
        return {"id": f"id{n:03}", "keyId": f"k{n:03}", "timestamp": timestamp}

    def test_policy(self):
        self.assertEqual((PAGE_SIZE, CACHE_SECONDS, RETENTION_HOURS), (50, 900, 24))

    def test_alias_dedup_and_stable_ties(self):
        a = [self.row(n) for n in range(60)]
        b = [self.row(n) for n in range(40, 70)]
        rows, meta = merge_page([a, b], False)
        self.assertEqual(len(rows), 50)
        self.assertEqual(rows[0]["id"], "id020")
        self.assertEqual(rows[-1]["id"], "id069")
        self.assertTrue(meta["hasMore"])
        self.assertEqual(meta["beforeId"], "id020")

    def test_empty_and_filtered_page_cursor(self):
        rows, meta = merge_page([], False)
        self.assertEqual(rows, [])
        self.assertIsNone(meta["beforeId"])

    def test_cursor_rejects_incomplete_or_invalid_values(self):
        for a,b in [("bad","id1"), ("2026-01-01T00:00:00Z",""), ("","id1"), ("2026-01-01T00:00:00Z","x?y")]:
            with self.assertRaises(ValueError):
                parse_cursor(a,b)
        self.assertEqual(parse_cursor("",""), ("",""))
        self.assertEqual(parse_cursor("2026-01-01T00:00:00.000Z","id1")[1],"id1")


@override_settings(WA_AKG_SESSION_ID="storage-fixture")
class StorageManagementTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username="storage-admin")
        self.operator = User.objects.create_user(username="storage-operator")
        self.operator.groups.add(Group.objects.get_or_create(name=GRUPO_WHATSAPP)[0])
        self.url = reverse("whatsapp_gerenciamento")

    @patch("usuarioSec.whatsapp_views.armazenamento_whatsapp")
    def test_cache_cleanup_requires_admin_and_matching_session(self, storage):
        data = {"acao": "limpar_cache_midia", "wa_session_id": "storage-fixture"}
        self.client.force_login(self.operator)
        self.assertEqual(self.client.post(self.url, data).status_code, 403)
        storage.assert_not_called()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, {**data, "wa_session_id": "old"}).status_code, 302)
        storage.assert_not_called()
        storage.return_value = {"status": True}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        storage.assert_called_once_with(sessao_id="storage-fixture", limpar_cache=True)
