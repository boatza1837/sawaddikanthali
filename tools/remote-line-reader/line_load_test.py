"""Read only the test OA; never call a financial API or open the wallet database."""
import asyncio
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import time
from reader import card, money, COLORS, record_error

ROOT = Path(__file__).resolve().parent
COLORS.update({"TEST QR": "96", "TEST DETECTED": "93", "TEST MATCHED": "92", "TEST SUMMARY": "95"})

def parse_test(text, run):
    m = re.fullmatch(r"CANTEEN_LOAD " + re.escape(run) + r" (\d{3})/100 CODE=([A-F0-9]{12}) AMOUNT=(\d+\.\d{2})", text.strip())
    if not m or not 1 <= int(m[1]) <= 100:
        return None
    return {"number": int(m[1]), "code": m[2], "amountText": m[3]}

def matches(actual, expected):
    return actual["code"] == expected["code"] and actual["amountText"] == money(expected["amount"])

async def main():
    import winrt.windows.foundation
    import winrt.windows.foundation.collections
    from winrt.windows.ui.notifications.management import UserNotificationListener, UserNotificationListenerAccessStatus
    from winrt.windows.ui.notifications import NotificationKinds, KnownNotificationBindings
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.platform == "win32":
        import ctypes
        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 4)
    fixture = json.loads((ROOT / "load-test-fixture.json").read_text(encoding="utf-8-sig"))
    expected = {x["number"]: x for x in fixture["records"]}
    if len(expected) != 100 or len({x["code"] for x in expected.values()}) != 100:
        raise ValueError("Invalid test fixture")
    listener = getattr(UserNotificationListener, "current", None)
    if listener is None:
        listener = UserNotificationListener.get_current()
    if listener.get_access_status() != UserNotificationListenerAccessStatus.ALLOWED:
        await listener.request_access_async()
    if listener.get_access_status() != UserNotificationListenerAccessStatus.ALLOWED:
        raise PermissionError("Windows notification access not allowed")
    card("TEST SUMMARY", [("เตรียมรับ 100 ข้อความ", "กรุณาย่อหน้าต่าง LINE ภายใน 10 วินาที"), ("Wallet จริง", "ไม่มีการเพิ่มเงิน")])
    await asyncio.sleep(10)
    initial = await listener.get_notifications_async(NotificationKinds.TOAST)
    seen = {f"{x.id}:{x.creation_time.isoformat()}" for x in initial}
    captured = {}
    conflicts = set()
    start = time.time()
    ready = dt.datetime.now(dt.timezone.utc).isoformat()
    report_path = ROOT / "load-test-report.json"
    def report(complete=False):
        data = {"run": fixture["run"], "ready": True, "readyAt": ready, "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(), "expected": 100, "captured": len(captured), "matched": sum(matches(x, expected[n]) for n, x in captured.items()), "conflicts": sorted(conflicts), "missing": sorted(set(expected) - set(captured)), "records": sorted(captured.values(), key=lambda x: x["number"]), "complete": complete, "financialEffect": "NONE"}
        temp = report_path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, report_path)
    card("TEST SUMMARY", [("ทดสอบ", "LINE จริง 100 ข้อความ / ไม่มีผลกับ Wallet"), ("บอต", "Canteen Test Bot"), ("สำคัญ", "ย่อ LINE ไว้ เพื่อให้ Windows ส่ง Notifications"), ("รอบ", fixture["run"])])
    for row in expected.values():
        card("TEST QR", [("สมาชิกทดสอบ", row["member"]), ("ยอดตั้งต้น", "50.00 บาท"), ("ยอดทศนิยม", money(row["amount"]) + " บาท"), ("CODE", row["code"]), ("สถานะ", "ข้อมูลทดสอบ รอข้อความจากบอต")])
    report()
    last_write = 0
    while time.time() - start < 600:
        if listener.get_access_status() != UserNotificationListenerAccessStatus.ALLOWED:
            raise PermissionError("Windows notification access revoked")
        toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
        for toast in toasts:
            key = f"{toast.id}:{toast.creation_time.isoformat()}"
            if key in seen:
                continue
            seen.add(key)
            if toast.app_info.display_info.display_name != "LINE":
                continue
            binding = toast.notification.visual.get_binding(KnownNotificationBindings.toast_generic)
            texts = [x.text for x in binding.get_text_elements()] if binding else []
            if len(texts) < 2 or texts[0].strip() != "Canteen Test Bot":
                continue
            actual = parse_test(" ".join(texts[1:]), fixture["run"])
            if not actual:
                continue
            number = actual["number"]
            if number in captured:
                if captured[number] != actual:
                    conflicts.add(number)
                continue
            captured[number] = actual
            ok = matches(actual, expected[number])
            card("TEST MATCHED" if ok else "REVIEW", [("รับผ่าน LINE", f"{number:03d}/100"), ("สมาชิกทดสอบ", expected[number]["member"]), ("ยอดที่อ่านได้", actual["amountText"] + " บาท"), ("CODE", actual["code"]), ("ผลเทียบ", "รหัสและยอดตรงกัน" if ok else "ไม่ตรงกับต้นฉบับ"), ("ยอด Wallet จริง", "ไม่มีการเพิ่มเงิน"), ("รับแล้ว", f"{len(captured)}/100")])
        if time.time() - last_write >= 1 or len(captured) == 100:
            report(len(captured) == 100)
            last_write = time.time()
        if len(captured) == 100:
            break
        await asyncio.sleep(0.2)
    report(True)
    card("TEST SUMMARY", [("อ่านครบ", f"{len(captured)}/100"), ("รหัส/ยอดตรง", f"{sum(matches(x, expected[n]) for n, x in captured.items())}/100"), ("ข้อความขัดแย้ง", len(conflicts)), ("รายงาน", "load-test-report.json"), ("Wallet", "ไม่เปลี่ยนยอดเงินจริง")])

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as error:
        record_error("LINE load test", error)
        raise SystemExit(1)
