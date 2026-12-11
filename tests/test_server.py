"""Integration and unit tests for ops-notes-api."""

from http.client import HTTPConnection
import json
import threading
import unittest

from app.config import Config
from app.db import SqliteRepository
from app.server import create_server


class OpsNotesApiTests(unittest.TestCase):
    """End-to-end HTTP tests against an ephemeral ThreadingHTTPServer."""

    @classmethod
    def setUpClass(cls) -> None:
        config = Config(
            host="127.0.0.1",
            port=0,
            database_url="sqlite:///:memory:",
            environment="test",
            log_level="WARNING",
            service_name="ops-notes-api",
            version="1.0.0-test",
        )
        cls.repo = SqliteRepository("sqlite:///:memory:")
        cls.server, cls.ctx = create_server(config=config, repo=cls.repo)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.repo.close()

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            content_type = resp.getheader("Content-Type", "")
            if "application/json" in content_type:
                return resp.status, json.loads(raw)
            return resp.status, raw
        finally:
            conn.close()

    def test_healthz_and_readyz(self) -> None:
        status, payload = self._request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")

        ready_status, ready_payload = self._request("GET", "/readyz")
        self.assertEqual(ready_status, 200)
        self.assertTrue(ready_payload["ready"])
        self.assertEqual(ready_payload["database"], "up")

    def test_create_list_and_get_note(self) -> None:
        status, created = self._request(
            "POST",
            "/api/v1/notes",
            {"title": "Verify RDS snapshot restore", "status": "open"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["title"], "Verify RDS snapshot restore")
        note_id = created["id"]

        list_status, listed = self._request("GET", "/api/v1/notes")
        self.assertEqual(list_status, 200)
        self.assertGreaterEqual(listed["count"], 1)
        self.assertTrue(any(n["id"] == note_id for n in listed["notes"]))

        get_status, fetched = self._request("GET", f"/api/v1/notes/{note_id}")
        self.assertEqual(get_status, 200)
        self.assertEqual(fetched["id"], note_id)

    def test_validation_and_not_found(self) -> None:
        bad_status, bad_payload = self._request("POST", "/api/v1/notes", {"title": "   "})
        self.assertEqual(bad_status, 400)
        self.assertIn("error", bad_payload)

        missing_status, _ = self._request("GET", "/api/v1/notes/999999")
        self.assertEqual(missing_status, 404)

    def test_metrics_endpoint(self) -> None:
        status, body = self._request("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertIsInstance(body, str)
        self.assertIn("http_requests_total", body)
        self.assertIn("db_connectivity_up 1", body)


if __name__ == "__main__":
    unittest.main()
