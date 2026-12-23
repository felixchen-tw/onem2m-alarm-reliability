"""告警 App：同一支程式在 MacBook 和手機 Termux 上跑，用 --mode 切換三種做法。

  direct     直接通知（基準）：MN-CSE 直接 NOTIFY 到這台
  mailbox    輪詢信箱：通知經 IN-CSE 存進 MAILBOX，這裡定期去拿
  discovery  直接通知，加上恢復連線後用 Discovery 把漏掉的補回來

設定從環境變數或 .env 讀：MN_URL、IN_URL（CSE 的 Tailscale 網址）、APP_HOST（這台的 Tailscale IP）、APP_PORT。
每收到一筆就寫一行 JSON 到 --log，重開同一個 log 會接著用，不會把收過的再算一次。
同一台要同時開兩個 App（Demo 時並排比較），各給不同的 --name 和 --port，訂閱就不會互相蓋掉。

  python3 ae/alarm_app.py --mode discovery --log results/app.jsonl
  python3 ae/alarm_app.py --mode direct --name direct --port 9091 --log results/direct.jsonl   # 另開一個並排
  python3 ae/alarm_app.py --mode mailbox --log results/run1.jsonl --offline 30:60 --duration 180   # 第 30 秒起 60 秒不送請求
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


def gaps(seqs: set[int], lo: int | None = None, hi: int | None = None) -> str:
    """把缺的序號寫成「#3、#7-#9」。lo 是 App 啟動後的第一筆，hi 是心跳看到的最新一筆；
    沒有這兩個就只看收到的最小到最大之間，整段都沒收到時會看不出來。"""
    top = seqs | ({hi} if hi is not None else set())
    if not top:
        return "無"
    bottom = min(seqs | top) if lo is None else lo
    out, run = [], []
    for n in sorted(set(range(bottom, max(top) + 1)) - seqs) + [None]:
        if run and n == run[-1] + 1:
            run.append(n)
            continue
        if run:
            out.append(f"#{run[0]}" if len(run) == 1 else f"#{run[0]}-#{run[-1]}")
        run = [n]
    return "、".join(out) or "無"


class AlarmApp:
    def __init__(self, mode: str, mn: CSE, inc: CSE, nu: str, log: Path, sub: str = "sub-app"):
        self.mode, self.mn, self.inc, self.nu, self.log, self.sub = mode, mn, inc, nu, log, sub
        self.seqs: set[int] = set()      # 收到的序號，畫面上用來算缺號
        self.recovered = 0               # 靠 Discovery 或信箱拿回來的筆數
        self.lo: int | None = None       # 啟動後應該收到的第一個序號
        self.hi: int | None = None       # 心跳看到 CSE 上最新的序號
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
                if rec.get("event") == "baseline":
                    self.lo = rec.get("lo")
                if "seq" in rec and not rec["dup"]:
                    self.seqs.add(rec["seq"])
                    self.recovered += rec["via"] != "notify"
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
            if dup:
                return
            self.seqs.add(seq)
            self.recovered += via != "notify"
            status = self.status()
        print(f"[{via}] #{seq} {a.get('src')} {a.get('value')} W  ｜{status}", flush=True)

    def status(self) -> str:
        return f"已收 {len(self.seqs)} 筆，其中補回 {self.recovered}，缺 {gaps(self.seqs, self.lo, self.hi)}"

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

    # ── 訂閱：每個 App 一個，名稱用 --name 區分，nu 依做法而定 ──
    def subscribe(self, replace: bool) -> bool:
        path = f"{ALARM}/{self.sub}"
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
        r = self.mn.create(ALARM, TY_SUB, {"rn": self.sub, "nu": [self.nu], "nct": 1, "enc": {"net": [3]},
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
            last = self.mn.retrieve(f"{ALARM}/la")
            self.lo = json.loads(last.res()["con"])["seq"] + 1 if last.ok else 1
            self.write(event="baseline", lo=self.lo, seen=sorted(self.seen), fetched=sorted(self.fetched))
        if not self.subscribe(replace=True):
            sys.exit("建立訂閱失敗：確認 MN-CSE 連得到，而且 MN-CSE 連得回 APP_HOST")
        if self.mode == "discovery":
            self.sync(self.mn, ALARM, self.seen)

    def unsubscribe(self) -> None:
        """結束時把自己的訂閱刪掉，免得 MN-CSE 一直往已經關掉的 App 送通知。"""
        self.mn.delete(f"{ALARM}/{self.sub}")

    def tick(self) -> None:
        """每隔一段時間做一次。直接通知的心跳只記斷線和恢復的時間，不補回。"""
        cse, cnt, known = (self.inc, MAILBOX, self.fetched) if self.mode == "mailbox" else (self.mn, ALARM, self.seen)
        latest = None if self.offline else cse.retrieve(f"{cnt}/la")
        if latest is None or not (latest.ok or latest.rsc == 4004):
            if self._connected:
                self.write(event="disconnected")
                print(f"⚠ 斷線  ｜{self.status()}", flush=True)
            self._connected = False
            return
        if self.mode == "direct":
            if not self._connected:
                self.write(event="reconnected")
                print(f"✓ 恢復連線（直接通知不補回）  ｜{self.status()}", flush=True)
            self._connected = True
            return
        new = name(latest.res()["ri"]).replace("-", "_") if latest.ok else None
        if latest.ok:
            try:   # 信箱裡的項目外面還包一層 {"key", "con"}
                a = json.loads(latest.res()["con"])
                seq = json.loads(a["con"])["seq"] if "key" in a else a["seq"]
                self.hi = seq if self.hi is None else max(self.hi, seq)
            except (KeyError, TypeError, ValueError):
                pass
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
        if back:
            print(f"✓ 恢復連線  ｜{self.status()}", flush=True)

    def set_offline(self, off: bool) -> None:
        """App 端斷線時停止往外送請求；通知那一半由 Mini PC 的 uplink.sh cut-app 丟封包。"""
        self.write(event="offline" if off else "online")
        self.offline = off


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("direct", "mailbox", "discovery"), required=True)
    ap.add_argument("--log", type=Path, default=Path("results/app.jsonl"))
    ap.add_argument("--interval", type=float, default=2, help="輪詢或心跳間隔（秒）")
    ap.add_argument("--offline", action="append", default=[], metavar="開始:長度", help="這段時間不送請求，搭配 uplink.sh cut-app；可以給多次")
    ap.add_argument("--name", help="訂閱名稱 sub-app-<名稱>，預設是 --mode")
    ap.add_argument("--port", type=int, help="接收通知的埠，預設讀 APP_PORT")
    ap.add_argument("--duration", type=float, default=0, help="跑幾秒後結束，0 是一直跑")
    a = ap.parse_args()
    env = load_env()
    port = a.port or int(env.get("APP_PORT", "9090"))
    mn = CSE(env["MN_URL"], "mn-cse", "mn-name", "CAlarmApp", timeout=2, log=None)
    inc = CSE(env["IN_URL"], "in-cse", "in-name", "CAlarmApp", timeout=2, log=None)
    nu = f"{env['IN_URL']}/~/in-cse/in-name/AE-Mailbox" if a.mode == "mailbox" else f"http://{env['APP_HOST']}:{port}/"
    app = AlarmApp(a.mode, mn, inc, nu, a.log, f"sub-app-{a.name or a.mode}")
    rx = NotificationReceiver(port=port, on_event=app.on_event)
    if a.mode != "mailbox":
        rx.start()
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
    app.unsubscribe()
    app.write(event="traffic", out=mn.traffic["requests"] + inc.traffic["requests"],
              out_bytes=mn.traffic["bytes"] + inc.traffic["bytes"], notify=rx.traffic["requests"], notify_bytes=rx.traffic["bytes"])
    print(f"結束：{app.status()}，重複 {app.dups} 筆")


if __name__ == "__main__":
    main()
