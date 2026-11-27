import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import sys
import types
from unittest.mock import patch
from reader import Store, parse_income, money, safe, Receiver

class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_winrt_is_logged_and_does_not_crash_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            receiver = Receiver({"agent_secret": "never-print-this-secret"}, None)
            async def stop_retry(_delay):
                receiver.stop.set()
            with patch.dict(sys.modules, {"winrt": types.ModuleType("winrt")}), patch("reader.ROOT", Path(tmp)), patch("reader.asyncio.sleep", stop_retry), contextlib.redirect_stdout(io.StringIO()):
                await receiver.capture()
            report = (Path(tmp) / "reader-error.log").read_text(encoding="utf-8")
            self.assertIn("Windows Notification startup", report)
            self.assertIn("ModuleNotFoundError", report)
            self.assertNotIn("never-print-this-secret", report)
            self.assertEqual(receiver.health, "UNKNOWN")

class ReaderTests(unittest.TestCase):
    def test_income_uses_transfer_amount_and_filters_source_account(self):
        text = "เงินเข้า: 50.01 บาท เข้าบัญชี XX8619 เมื่อ 28/11/69 11:47 ยอดเงินที่ใช้ได้ 9,509.42 บาท"
        self.assertEqual(parse_income(text, "8619")["amount"], 5001)
        self.assertIsNone(parse_income(text, "0000"))
        self.assertIsNone(parse_income(text.replace("เงินเข้า", "เงินออก"), "8619"))
        self.assertEqual(money(4999), "49.99")
        self.assertNotIn("\x1b", safe("name\x1b[31m\nTEST"))

    def test_queue_survives_reopen_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "queue.sqlite3"
            store = Store(path)
            self.assertTrue(store.remember("bank event"))
            self.assertFalse(store.remember("bank event"))
            store.db.close()
            reopened = Store(path)
            self.assertEqual(reopened.rows("SELECT status FROM outbox")[0]["status"], "PENDING")
            self.assertFalse(reopened.remember("bank event"))
            reopened.db.close()

    def test_paid_display_requires_server_paid_and_only_prints_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "queue.sqlite3")
            item = {"id": "fixture", "amount": 5001, "requestedAmount": 5000, "member": "Test member", "status": "PENDING"}
            result = {"created": [item], "updates": [], "cursor": {"time": "2026-11-28T00:00:00.000Z", "id": "fixture"}}
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                store.feed(result)
                self.assertNotIn("[PAID]", output.getvalue())
                item["status"] = "PAID"
                store.feed({**result, "created": [], "updates": [item]})
                store.feed({**result, "created": [], "updates": [item]})
            self.assertEqual(output.getvalue().count("[PAID]"), 1)
            store.db.close()

    def test_request_signs_exact_utf8_body_and_uses_only_configured_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "queue.sqlite3")
            receiver = Receiver({"agent_id": "fixture", "agent_secret": "x" * 32, "endpoint": "https://fixture.invalid"}, store)
            class Response(io.BytesIO):
                pass
            response = Response(b'{"queued":true}')
            with patch("reader.urllib.request.build_opener") as opener:
                opener.return_value.open.return_value = response
                result = receiver.request("event", text="เงินเข้า: 50.01")
                request = opener.return_value.open.call_args[0][0]
                import hashlib, hmac
                self.assertEqual(request.headers["X-connext-signature"], hmac.new(b"x" * 32, request.data, hashlib.sha256).hexdigest())
                self.assertEqual(json.loads(request.data)["text"], "เงินเข้า: 50.01")
                self.assertTrue(result["queued"])
            store.db.close()

if __name__ == "__main__":
    unittest.main()
