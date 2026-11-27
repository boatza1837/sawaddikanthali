"""Smart Canteen receiver. Run on the Windows PC hosting LINE, not via SMB remotely."""
import argparse
import asyncio
import ctypes
import datetime as dt
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
COLORS = {"QR CREATED": "96", "DETECTED": "93", "PAID": "92", "REVIEW": "91", "STATUS": "95", "QUEUED": "93"}
OUTPUT = threading.Lock()
ERROR_TIMES = {}
INCOME = re.compile(r"^เงินเข้า:\s*([\d,]+\.\d{2}) บาท เข้าบัญชี XX(\d{4}) เมื่อ (\d{2}/\d{2}/\d{2} \d{2}:\d{2}) ยอดเงินที่ใช้ได้ [\d,]+\.\d{2} บาท$")

def money(satang):
    return f"{satang // 100:,}.{satang % 100:02d}"

def safe(value):
    # Member names must never inject terminal control sequences or extra rows.
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(value))[:120]

def card(kind, fields):
    color = COLORS.get(kind, "97")
    with OUTPUT:
        print(f"\n\033[{color}m" + "═" * 76)
        print(f" [{kind}] SMART CANTEEN  {dt.datetime.now():%Y-%m-%d %H:%M:%S}")
        for label, value in fields:
            print(f"  • {label:<18} : {safe(value)}")
        print("═" * 76 + "\033[0m", flush=True)

def record_error(stage, error):
    """Record no config, credentials or chat content; keep last startup/API traceback."""
    key = (stage, type(error).__name__, str(error))
    if time.monotonic() - ERROR_TIMES.get(key, -1000) < 30:
        return
    ERROR_TIMES[key] = time.monotonic()
    try:
        detail = traceback.format_exc()
    except Exception:
        detail = f"{type(error).__name__}: {error}"
    report = f"{dt.datetime.now().isoformat()} | {stage}\nPython {sys.version}\n{detail}"
    try:
        (ROOT / "reader-error.log").write_text(report, encoding="utf-8")
    except OSError:
        pass
    card("REVIEW", [("จุดที่ขัดข้อง", stage), ("รายละเอียด", f"{type(error).__name__}: {error}"), ("ไฟล์ตรวจสอบ", "reader-error.log"), ("สถานะ", "ยังไม่พร้อมอ่านแจ้งเตือน / ลองใหม่อัตโนมัติ")])

def intent_card(kind, item):
    fields = [("เพื่อสมาชิก", item["member"]), ("ยอดที่เลือก", money(item.get("requestedAmount") or item["amount"]) + " บาท"),
              ("ยอดโอนตาม QR", money(item["amount"]) + " บาท"), ("เศษสตางค์", f".{item['amount'] % 100:02d}"),
              ("รหัสรายการ", item["id"]), ("สถานะ", "เติม Wallet สำเร็จบนเซิร์ฟเวอร์" if kind == "PAID" else "รอรับเงิน / ห้ามโอนซ้ำ")]
    card(kind, fields)

def parse_income(text, account):
    m = INCOME.fullmatch(text.strip())
    if not m or m[2] != account:
        return None
    whole, fraction = m[1].replace(",", "").split(".")
    amount = int(whole) * 100 + int(fraction)
    return {"amount": amount, "bankTime": m[3], "account": m[2]} if 0 < amount <= 1000000 else None

class Store:
    def __init__(self, path):
        self.path = path
        self.guard = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=DELETE;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,text TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'PENDING',attempts INTEGER NOT NULL DEFAULT 0,next_at REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS intents(id TEXT PRIMARY KEY,data TEXT NOT NULL,status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)

    def execute(self, sql, args=()):
        with self.guard:
            return self.db.execute(sql, args)

    def rows(self, sql, args=()):
        with self.guard:
            return [dict(x) for x in self.db.execute(sql, args).fetchall()]

    def remember(self, text):
        event_id = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return self.execute("INSERT OR IGNORE INTO outbox(id,text) VALUES (?,?)", (event_id, text)).rowcount == 1

    def feed(self, result):
        for item in result["created"] + result["updates"]:
            old = self.rows("SELECT status FROM intents WHERE id=?", (item["id"],))
            self.execute("INSERT INTO intents(id,data,status) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,status=excluded.status", (item["id"], json.dumps(item, ensure_ascii=False), item["status"]))
            if item["status"] == "PAID" and (not old or old[0]["status"] != "PAID"):
                intent_card("PAID", item)
            elif not old and item["status"] == "PENDING":
                intent_card("QR CREATED", item)
        self.execute("INSERT INTO meta(key,value) VALUES ('cursor',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(result["cursor"]),))

class Receiver:
    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store
        self.health = "UNKNOWN"
        self.stop = threading.Event()
        self.tracked_offset = 0

    def request(self, action, **values):
        payload = {"sentAt": int(time.time() * 1000), "agentId": self.cfg["agent_id"], "action": action, **values}
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(self.cfg["agent_secret"].encode("utf-8"), body, hashlib.sha256).hexdigest()
        request = urllib.request.Request(self.cfg["endpoint"], body, {"Content-Type": "application/json", "x-connext-signature": signature}, method="POST")
        try:
            # Redirects are forbidden: a signing credential must never follow another host.
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *args, **kwargs):
                    return None
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=12) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                code = json.loads(error.read(4096)).get("error", "HTTP_ERROR")
            except (ValueError, AttributeError):
                code = "HTTP_ERROR"
            raise RemoteError(error.code, safe(code)) from None

    def worker(self):
        next_health = next_feed = 0
        last_network = None
        while not self.stop.is_set():
            try:
                now = time.monotonic()
                if now >= next_health:
                    line = subprocess.run(["tasklist", "/FI", "IMAGENAME eq LINE.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
                    health = self.health
                    if line.returncode != 0:
                        health = "UNKNOWN"
                    elif self.health == "ONLINE" and '"line.exe"' not in line.stdout.casefold():
                        health = "LINE_STOPPED"
                    self.request("health", health=health)
                    next_health = now + 15
                # Bound each batch so feeds/heartbeats are not starved by a large outbox.
                for entry in self.store.rows("SELECT * FROM outbox WHERE status='PENDING' AND next_at<=? ORDER BY rowid LIMIT 5", (time.time(),)):
                    try:
                        result = self.request("event", text=entry["text"])
                        self.store.execute("UPDATE outbox SET status='SENT' WHERE id=?", (entry["id"],))
                        card("QUEUED", [("ผลส่งข้อความ", "เซิร์ฟเวอร์รับเข้าคิวแล้ว"), ("สถานะคิว", result.get("jobStatus", "PENDING")), ("ยืนยันสำเร็จ", "รอ PAID จากเซิร์ฟเวอร์เท่านั้น")])
                    except (RemoteError, OSError, ValueError) as error:
                        if isinstance(error, RemoteError) and error.status in (400, 409, 422):
                            self.store.execute("UPDATE outbox SET status='REVIEW' WHERE id=?", (entry["id"],))
                            card("REVIEW", [("ตรวจสอบรายการ", error.code), ("การดำเนินการ", "เก็บข้อความไว้ ไม่เพิ่มเงินเอง")])
                        else:
                            attempts = entry["attempts"] + 1
                            self.store.execute("UPDATE outbox SET attempts=?,next_at=? WHERE id=?", (attempts, time.time() + min(60, 2 ** min(attempts, 6)), entry["id"]))
                            raise
                if now >= next_feed:
                    all_tracked = [x["id"] for x in self.store.rows("SELECT id FROM intents WHERE status='PENDING' ORDER BY id")]
                    if self.tracked_offset >= len(all_tracked):
                        self.tracked_offset = 0
                    tracked = all_tracked[self.tracked_offset:self.tracked_offset + 100]
                    self.tracked_offset += len(tracked)
                    cursor = self.store.rows("SELECT value FROM meta WHERE key='cursor'")
                    args = {"tracked": tracked}
                    if cursor:
                        args["after"] = json.loads(cursor[0]["value"])
                    result = self.request("feed", **args)
                    self.store.feed(result)
                    next_feed = now + (0.1 if result.get("more") else 3)
                if last_network is not True:
                    card("STATUS", [("เชื่อมต่อเว็บ", "ONLINE"), ("หน้าจอนี้", "QR CREATED → DETECTED → PAID"), ("ตรวจล็อกอิน LINE", "ยังไม่ได้ตรวจหน้าล็อกอิน")])
                last_network = True
            except Exception as error:
                if last_network is not False:
                    card("STATUS", [("เชื่อมต่อเว็บ", "OFFLINE / รอลองใหม่"), ("สาเหตุ", error.code if isinstance(error, RemoteError) else type(error).__name__), ("คิวข้อความ", "เก็บบนดิสก์ของเครื่องนี้ไว้แล้ว")])
                last_network = False
                self.stop.wait(3)
            self.stop.wait(0.2)

    async def capture(self):
        while not self.stop.is_set():
            try:
                import winrt.windows.foundation
                import winrt.windows.foundation.collections
                from winrt.windows.ui.notifications.management import UserNotificationListener, UserNotificationListenerAccessStatus
                from winrt.windows.ui.notifications import NotificationKinds, KnownNotificationBindings
                listener = getattr(UserNotificationListener, "current", None)
                if listener is None:
                    listener = UserNotificationListener.get_current()
                if listener.get_access_status() != UserNotificationListenerAccessStatus.ALLOWED:
                    self.health = "NOTIFICATIONS_DENIED"
                    card("STATUS", [("สิทธิ์ Windows", "กรุณาอนุญาตอ่าน Notifications บนเครื่องที่เปิด LINE")])
                    await listener.request_access_async()
                break
            except Exception as error:
                self.health = "UNKNOWN"
                record_error("Windows Notification startup", error)
                await asyncio.sleep(5)
        else:
            return
        baseline = set()
        initialized = False
        while not self.stop.is_set():
            try:
                if listener.get_access_status() != UserNotificationListenerAccessStatus.ALLOWED:
                    self.health = "NOTIFICATIONS_DENIED"
                    await asyncio.sleep(2)
                    continue
                toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
                self.health = "ONLINE"
                for toast in toasts:
                    key = f"{toast.id}:{toast.creation_time.isoformat()}"
                    if key in baseline:
                        continue
                    if not initialized:
                        baseline.add(key)
                        continue
                    if toast.app_info.display_info.display_name != "LINE":
                        baseline.add(key)
                        continue
                    binding = toast.notification.visual.get_binding(KnownNotificationBindings.toast_generic)
                    texts = [x.text for x in binding.get_text_elements()] if binding else []
                    if len(texts) < 2 or texts[0].strip() != "Krungthai Connext":
                        baseline.add(key)
                        continue
                    age = time.time() - toast.creation_time.timestamp()
                    if age < -60 or age > 180:
                        baseline.add(key)
                        continue
                    text = " ".join(texts[1:]).strip()
                    parsed = parse_income(text, self.cfg["account_suffix"])
                    if parsed and self.store.remember(text):
                        matches = self.store.rows("SELECT data FROM intents WHERE status='PENDING'")
                        candidates = [json.loads(x["data"]) for x in matches if json.loads(x["data"])["amount"] == parsed["amount"]]
                        fields = [("ยอดเงินเข้า", money(parsed["amount"]) + " บาท"), ("บัญชีรับ", "XX" + parsed["account"]), ("เวลาธนาคาร", parsed["bankTime"])]
                        fields += [("เพื่อสมาชิก", candidates[0]["member"] if len(candidates) == 1 else "รอเซิร์ฟเวอร์จับคู่"), ("สถานะ", "ตรวจพบแจ้งเตือน / รอเซิร์ฟเวอร์ยืนยัน")]
                        card("DETECTED", fields)
                    baseline.add(key)
                initialized = True
            except Exception as error:
                self.health = "UNKNOWN"
                record_error("Windows Notification capture", error)
                await asyncio.sleep(2)
            await asyncio.sleep(0.2)

class RemoteError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="Offline display example; no network or wallet access")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.platform == "win32":
        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 4)
    if args.demo:
        card("STATUS", [("MODE", "OFFLINE DEMO / ตัวอย่างเท่านั้น ไม่มีผลทางการเงิน")])
        item = {"id": "DEMO-NO-PAYMENT", "member": "สมาชิกตัวอย่าง", "amount": 5001, "requestedAmount": 5000}
        intent_card("QR CREATED", item)
        card("DETECTED", [("ยอดเงินเข้า", "50.01 บาท"), ("ตัวอย่างเท่านั้น", "ไม่ส่งข้อความและไม่เติมเงินจริง")])
        intent_card("PAID", item)
        return
    if sys.platform != "win32":
        raise SystemExit("Run on the Windows PC hosting LINE.")
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    if cfg["endpoint"] != "https://sawaddikanthali.vercel.app/api/connext-agent" or len(cfg.get("agent_secret", "")) < 32:
        raise SystemExit("Invalid endpoint or missing receiver secret.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.168.0.1", 9))
        if probe.getsockname()[0] != cfg["expected_ipv4"]:
            raise SystemExit("Open run.bat on 192.168.0.101, not on the other computer via Z:.")
    local = Path(os.environ["LOCALAPPDATA"]) / "SmartCanteenReader"
    local.mkdir(parents=True, exist_ok=True)
    import msvcrt
    lock_file = (local / "receiver.lock").open("a+b")
    lock_file.seek(0)
    lock_file.write(b"1")
    lock_file.flush()
    lock_file.seek(0)
    try:
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise SystemExit("Smart Canteen receiver is already running on this PC.")
    store = Store(local / "queue.sqlite3")
    receiver = Receiver(cfg, store)
    card("STATUS", [("เครื่องรับ LINE", cfg["expected_ipv4"]), ("คิวถาวร", local), ("เริ่มต้น", "ไม่ประมวลผลแจ้งเตือนเก่า"), ("FlowTrack", "ใช้ร่วมกันได้ ไม่ลบแจ้งเตือน")])
    worker = threading.Thread(target=receiver.worker, daemon=True)
    worker.start()
    try:
        asyncio.run(receiver.capture())
    except KeyboardInterrupt:
        pass
    finally:
        receiver.stop.set()
        worker.join(timeout=15)
        lock_file.close()

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        record_error("Receiver startup", error)
        raise SystemExit(1)
