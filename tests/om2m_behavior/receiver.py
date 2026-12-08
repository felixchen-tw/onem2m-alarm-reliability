"""通知接收器：當 subscription 的 notificationURI。

可以在測試中途切換行為，模擬各種「收不到」：
  ok       回 HTTP 200 + X-M2M-RSC: 2000（正常）
  http204  回 HTTP 204、不帶 X-M2M-RSC（HTTP 上算成功，看 OM2M 認不認）
  http500  回 HTTP 500 + X-M2M-RSC: 5000（接收端出錯）
  down     關掉 listening socket，連線會被拒絕（模擬接收端離線）
  blackhole 收下連線但不回應，直到 OM2M 逾時（模擬封包被丟、NAT 失效）

單獨執行：python3 receiver.py --port 9090   （Ctrl-C 結束，通知印到螢幕並寫成 JSONL）
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODES = ("ok", "http204", "http500", "down", "blackhole")


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"

    def log_message(self, *a):  # 安靜
        pass

    def do_POST(self):
        rx = self.server.owner
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = raw.decode("utf-8", "replace")
        mode = rx.mode
        rx._record(self.path, dict(self.headers), body, mode)
        if mode == "blackhole":
            rx._blackhole.wait(rx.blackhole_seconds)
            return
        if mode == "http204":
            self.send_response(204)
            self.end_headers()
            return
        code, rsc = (500, "5000") if mode == "http500" else (200, "2000")
        self.send_response(code)
        self.send_header("X-M2M-RSC", rsc)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_PUT = do_POST


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    owner: "NotificationReceiver"


class NotificationReceiver:
    def __init__(self, bind: str = "0.0.0.0", port: int = 9090, jsonl: str | Path | None = None,
                 blackhole_seconds: float = 30.0):
        self.bind, self.port = bind, port
        self.jsonl = Path(jsonl) if jsonl else None
        self.blackhole_seconds = blackhole_seconds
        self.events: list[dict] = []
        self._lock = threading.Lock()
        self._srv: _Server | None = None
        self._thread: threading.Thread | None = None
        self._blackhole = threading.Event()
        self.mode = "ok"

    # ── 控制 ──
    def start(self) -> None:
        if self._srv:
            return
        self._srv = _Server((self.bind, self.port), _Handler)
        self._srv.owner = self
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if not self._srv:
            return
        self._blackhole.set()
        self._srv.shutdown()
        self._srv.server_close()
        self._srv = None
        self._blackhole.clear()

    def set_mode(self, mode: str) -> None:
        assert mode in MODES, mode
        if mode == "down":
            self.stop()
        else:
            self.start()
            if self.mode == "blackhole":
                self._blackhole.set()
                time.sleep(0.05)
                self._blackhole.clear()
        self.mode = mode

    # ── 紀錄 ──
    def _record(self, path, headers, body, mode):
        ev = {"t": time.time(), "path": path, "mode": mode, "verification": is_verification(body),
              "subscription_deletion": _get(body, "sud"),
              "sur": _get(body, "sur"),
              "resource": notified_resource(body),
              "headers": {k: v for k, v in headers.items() if k.lower().startswith("x-m2m")},
              "body": body}
        with self._lock:
            self.events.append(ev)
        if self.jsonl:
            self.jsonl.parent.mkdir(parents=True, exist_ok=True)
            with self.jsonl.open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def snapshot(self) -> list[dict]:
        with self._lock:
            return list(self.events)

    def mark(self) -> int:
        """回傳目前事件數，之後用 since(mark) 取新事件。"""
        with self._lock:
            return len(self.events)

    def since(self, mark: int) -> list[dict]:
        with self._lock:
            return self.events[mark:]

    def wait_for(self, pred, timeout: float, since: int = 0) -> list[dict]:
        """等到 since 之後有符合 pred 的事件，或逾時。回傳符合的事件。"""
        end = time.time() + timeout
        while True:
            hits = [e for e in self.since(since) if pred(e)]
            if hits or time.time() >= end:
                return hits
            time.sleep(0.1)


# ── 解析通知內容（OM2M JSON：{"m2m:sgn": {"nev": {"rep": {...}, "net": 1}, "sur": ..., "vrq": ...}}）──
def _sgn(body) -> dict:
    if isinstance(body, dict):
        return body.get("m2m:sgn") or body.get("sgn") or {}
    return {}


def _get(body, key):
    return _sgn(body).get(key)


def is_verification(body) -> bool:
    return bool(_get(body, "vrq"))


def notified_resource(body) -> dict | None:
    """取出通知裡帶的資源（例如 contentInstance），回傳 {"ri":..., "rn":..., "con":..., "ty":...}。"""
    nev = _get(body, "nev") or {}
    rep = nev.get("rep") if isinstance(nev, dict) else None
    if not isinstance(rep, dict):
        return None
    inner = rep
    if len(rep) == 1 and isinstance(next(iter(rep.values())), dict):
        inner = next(iter(rep.values()))
    return {k: inner.get(k) for k in ("ri", "rn", "ty", "con", "ct") if k in inner} or None


def main():
    ap = argparse.ArgumentParser(description="oneM2M 通知接收器")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9090)
    ap.add_argument("--mode", default="ok", choices=[m for m in MODES if m != "down"])
    ap.add_argument("--jsonl", default="notifications.jsonl")
    a = ap.parse_args()
    rx = NotificationReceiver(a.bind, a.port, a.jsonl)
    rx.set_mode(a.mode)
    print(f"listening on {a.bind}:{a.port} mode={a.mode} → {a.jsonl}")
    seen = 0
    try:
        while True:
            time.sleep(0.5)
            for ev in rx.since(seen):
                tag = "VRQ" if ev["verification"] else "NOTIFY"
                print(f"{time.strftime('%H:%M:%S')} {tag} sur={ev['sur']} res={ev['resource']}")
            seen = rx.mark()
    except KeyboardInterrupt:
        rx.stop()


if __name__ == "__main__":
    main()
