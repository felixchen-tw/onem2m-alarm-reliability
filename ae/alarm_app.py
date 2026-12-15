"""告警 App：同一支程式在 MacBook 和手機 Termux 上跑，用 --mode 切換三種做法。

  direct     直接通知（基準）：MN-CSE 直接 NOTIFY 到這台
  mailbox    輪詢信箱：通知經 IN-CSE 存進 MAILBOX，這裡定期去拿
  discovery  直接通知，加上恢復連線後用 Discovery 把漏掉的補回來

設定從環境變數或 .env 讀：MN_URL、IN_URL（CSE 的 Tailscale 網址）、APP_HOST（這台的 Tailscale IP）、APP_PORT。
每收到一筆就寫一行 JSON 到 --log，重開同一個 log 會接著用，不會把收過的再算一次。

  python3 ae/alarm_app.py --mode discovery --log results/app.jsonl
  python3 ae/alarm_app.py --mode discovery --log results/run1.jsonl --offline 30:60 --duration 180   # 第 30 秒起斷線 60 秒
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from om2m import CSE, TY_SUB, load_env, uril
from receiver import NotificationReceiver

ALARM = "AE-AlarmRule/ALARM"
MAILBOX = "AE-AlarmApp/MAILBOX"


def name(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


class AlarmApp:
    def __init__(self, mode: str, mn: CSE, inc: CSE, nu: str, log: Path, receiver=None):
        self.mode, self.mn, self.inc, self.nu, self.log, self.receiver = mode, mn, inc, nu, log, receiver
        self.seen: set[str] = set()      # 收過的告警，用 MN-CSE 上的資源名稱（cin_…，跟 resourceID 一對一）
        self.fetched: set[str] = set()   # 拿過的 MAILBOX 項目
        self.offline = False
        self.unique = self.dups = 0
        self._lock = threading.Lock()
        self._late: str | None = None    # 上次心跳看到、但通知還沒到的那筆
        self._connected = True
        self.resumed = log.exists()
        if self.resumed:
            for line in log.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                self.seen.update(rec.get("seen", [rec["key"]] if "key" in rec else []))
                self.fetched.update(rec.get("fetched", [rec["box"]] if rec.get("box") else []))
        log.parent.mkdir(parents=True, exist_ok=True)

    def write(self, **rec) -> None:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), **rec}, ensure_ascii=False) + "\n")

    def accept(self, key: str, con: str, via: str, box: str | None = None) -> None:
        """登記一筆告警；通知和補回可能送來同一筆，第二次起只記成重複。"""
        try:
            a = json.loads(con)
            seq, t_gen = a["seq"], a["t_gen"]
        except (KeyError, TypeError, ValueError):
            self.write(event="bad_content", name=key)
            a, seq, t_gen = None, None, None
        with self._lock:
            dup = key in self.seen
            self.seen.add(key)
            if box:
                self.fetched.add(box)
            if a is None:
                return
            self.dups += dup
            self.unique += not dup
            self.write(key=key, seq=seq, t_gen=t_gen, via=via, dup=dup, box=box)
        if not dup:
            print(f"[{via}] #{seq} {a.get('src')} {a.get('value')} W", flush=True)

    def on_event(self, ev: dict) -> None:
        if ev["mode"] == "ok" and not ev["verification"] and ev["resource"]:
            self.accept(ev["resource"]["rn"], ev["resource"]["con"], "notify")

    # ── 兩種做法共用：列出 container 裡全部項目，把沒看過的拿回來 ──
    def sync(self, cse: CSE, cnt: str, known: set[str]) -> bool:
        listing = cse.discover(cnt, ty=4)
        if not listing.ok:
            return False
        todo = [u for u in uril(listing) if name(u) not in known]
        with ThreadPoolExecutor(8) as pool:   # 逐筆拿會被來回時間拖慢，漏幾十筆就要好幾秒
            return all(list(pool.map(lambda u: self.fetch(cse, cnt, u), todo)))

    def fetch(self, cse: CSE, cnt: str, uri: str) -> bool:
        if self.offline:
            return False
        r = cse.retrieve(uri)
        if r.rsc == 4004:      # 列出之後剛好被 mni 擠掉
            return True
        if not r.ok:
            return False
        con = r.res()["con"]
        if cnt == MAILBOX:
            box = json.loads(con)
            self.accept(box["key"], box["con"], "mailbox", name(uri))
        else:
            self.accept(name(uri), con, "discovery")
        return True

    # ── 訂閱：同一時間只留一個 sub-app，nu 依做法而定 ──
    def subscribe(self, replace: bool) -> bool:
        path = f"{ALARM}/sub-app"
        exists = self.mn.exists(path)
        if exists is None:
            return False
        if exists and not replace:
            return True
        if exists and not self.mn.delete(path).ok:
            return False
        acp = self.mn.retrieve("acp-sub-app")
        if not acp.ok:
            return False
        r = self.mn.create(ALARM, TY_SUB, {"rn": "sub-app", "nu": [self.nu], "nct": 1, "enc": {"net": [3]},
                                           "acpi": [acp.res()["ri"]]})
        self.write(event="subscribe", rsc=r.rsc)
        return r.ok

    def start(self) -> None:
        if not self.resumed:   # 第一次跑：之前的告警不算漏接
            for cse, cnt, known in ((self.mn, ALARM, self.seen), (self.inc, MAILBOX, self.fetched)):
                r = cse.discover(cnt, ty=4)
                if not r.ok:
                    sys.exit(f"讀不到 {cse.cse_id}/{cnt}：rsc={r.rsc} {r.error or r.body}")
                known.update(map(name, uril(r)))
            self.write(event="baseline", seen=sorted(self.seen), fetched=sorted(self.fetched))
        if not self.subscribe(replace=True):
            sys.exit("建立訂閱失敗：確認 MN-CSE 連得到，而且 MN-CSE 連得回 APP_HOST")
        if self.mode == "discovery":
            self.sync(self.mn, ALARM, self.seen)

    def tick(self) -> None:
        """每隔一段時間做一次；直接通知沒有事要做。"""
        if self.mode == "direct":
            return
        cse, cnt, known = (self.inc, MAILBOX, self.fetched) if self.mode == "mailbox" else (self.mn, ALARM, self.seen)
        latest = None if self.offline else cse.retrieve(f"{cnt}/la")
        if latest is None or not (latest.ok or latest.rsc == 4004):
            if self._connected:
                self.write(event="disconnected")
            self._connected = False
            return
        new = name(latest.res()["ri"]).replace("-", "_") if latest.ok else None
        if new in known:
            new = None
        if self.mode == "mailbox":
            need = new is not None
        else:
            # 剛恢復連線一定補一次；平常最新一筆連續兩次心跳都沒收到通知才補，避免跟還在路上的通知搶
            need = not self._connected or (new is not None and new == self._late)
            self._late = new
        back = not self._connected
        if back:
            self.write(event="reconnected")
        if back and self.mode == "discovery" and not self.subscribe(replace=False):
            return             # 還沒真的恢復，下一次再試
        if need and not self.sync(cse, cnt, known):
            return
        self._connected = True
        if need and self.mode == "discovery":
            self.write(event="recovered")

    def set_offline(self, off: bool) -> None:
        """模擬 App 端斷線：不收通知，也不往外送請求。"""
        self.write(event="offline" if off else "online")
        self.offline = off
        if self.receiver:
            self.receiver.set_mode("reset" if off else "ok")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("direct", "mailbox", "discovery"), required=True)
    ap.add_argument("--log", type=Path, default=Path("results/app.jsonl"))
    ap.add_argument("--interval", type=float, default=2, help="輪詢或心跳間隔（秒）")
    ap.add_argument("--offline", action="append", default=[], metavar="開始:長度", help="模擬斷線，可以給多次")
    ap.add_argument("--duration", type=float, default=0, help="跑幾秒後結束，0 是一直跑")
    a = ap.parse_args()
    env = load_env()
    port = int(env.get("APP_PORT", "9090"))
    mn = CSE(env["MN_URL"], "mn-cse", "mn-name", "CAlarmApp", timeout=2, log=None)
    inc = CSE(env["IN_URL"], "in-cse", "in-name", "CAlarmApp", timeout=2, log=None)
    nu = f"{env['IN_URL']}/~/in-cse/in-name/AE-Mailbox" if a.mode == "mailbox" else f"http://{env['APP_HOST']}:{port}/"
    app = AlarmApp(a.mode, mn, inc, nu, a.log)
    if a.mode != "mailbox":
        app.receiver = NotificationReceiver(port=port, on_event=app.on_event)
        app.receiver.start()
    # 建立訂閱要等 MN-CSE 送完驗證請求，比平常的請求久
    mn.timeout = inc.timeout = 15
    app.start()
    mn.timeout = inc.timeout = 2
    app.write(event="start", mode=a.mode, interval=a.interval)
    print(f"App 啟動：{a.mode}", flush=True)
    t0 = time.monotonic()
    for spec in a.offline:
        begin, length = map(float, spec.split(":"))
        for delay, off in ((begin, True), (begin + length, False)):
            t = threading.Timer(delay, app.set_offline, [off])
            t.daemon = True
            t.start()
    try:
        while not a.duration or time.monotonic() - t0 < a.duration:
            app.tick()
            time.sleep(a.interval)
    except KeyboardInterrupt:
        pass
    print(f"結束：收到 {app.unique} 筆，重複 {app.dups} 筆")


if __name__ == "__main__":
    main()
