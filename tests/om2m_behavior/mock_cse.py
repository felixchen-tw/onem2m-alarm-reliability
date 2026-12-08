"""模擬 CSE：只用來驗證實測腳本能跑完，**不是** OM2M 的實測結果。

行為依照 docs/om2m-static-findings.md 對 OM2M 1.4.1 的靜態檢查推論刻意模仿：
- 通知只送一次，不重送、不暫存；只有 HTTP 200 或 X-M2M-RSC: 2000 算成功
- 連續失敗超過門檻刪除訂閱；成功一次就歸零
- pn 會存、會回讀，但不補送
- pollingChannel 可建立，pollingChannelURI RETRIEVE 回 5001
- Discovery 支援 fu / ty / lim，忽略 cra
- 建立訂閱時對 http 的 nu 送驗證請求
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SHORT = {2: "m2m:ae", 3: "m2m:cnt", 4: "m2m:cin", 5: "m2m:cb", 15: "m2m:pch", 23: "m2m:sub"}
PREFIX = {2: "ae", 3: "cnt", 4: "cin", 15: "pch", 23: "sub"}
HTTP_OF = {2000: 200, 2001: 201, 2002: 200, 2004: 200, 4000: 400, 4004: 404, 4005: 405,
           4105: 409, 5000: 500, 5001: 501, 5204: 500}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


class MockCSE:
    def __init__(self, host="127.0.0.1", port=0, cse_id="in-cse", cse_name="in-name", failed_limit=3):
        self.cse_id, self.cse_name, self.limit = cse_id, cse_name, failed_limit
        self.base = f"/{cse_id}/{cse_name}"
        self.lock = threading.RLock()
        self.res: dict[str, dict] = {self.base: {"ty": 5, "attrs": {"ri": f"/{cse_id}", "rn": cse_name, "csi": f"/{cse_id}",
                                                                    "cst": 1, "ty": 5, "ct": _now()}}}
        self.counter = 0
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, rsc: int, body: dict | None = None):
                raw = json.dumps(body).encode() if body is not None else b""
                self.send_response(HTTP_OF.get(rsc, 500))
                self.send_header("X-M2M-RSC", str(rsc))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _path(self):
                u = urllib.parse.urlparse(self.path)
                p = urllib.parse.unquote(u.path)
                if p.startswith("/~"):
                    p = p[2:]
                return p.rstrip("/"), urllib.parse.parse_qs(u.query)

            def do_GET(self):
                p, q = self._path()
                self._send(*owner.retrieve(p, q))

            def do_POST(self):
                p, _ = self._path()
                ct = self.headers.get("Content-Type", "")
                ty = int(ct.split("ty=")[1]) if "ty=" in ct else None
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                self._send(*owner.create(p, ty, body))

            def do_DELETE(self):
                p, _ = self._path()
                self._send(*owner.delete(p))

        self.srv = ThreadingHTTPServer((host, port), H)
        self.srv.daemon_threads = True
        self.url = f"http://{host}:{self.srv.server_address[1]}"

    def start(self):
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()

    # ── 資源操作 ──
    def retrieve(self, p, q):
        with self.lock:
            if p.endswith("/pcu") and p[:-4] in self.res:
                return 5001, {"m2m:dbg": "Retrieve operation on PollingChannelURI is not implemented"}
            if p not in self.res:
                return 4004, {"m2m:dbg": "Resource not found"}
            if q.get("fu") == ["1"]:
                tys = {int(t) for t in q.get("ty", [])}
                lim = int(q["lim"][0]) if "lim" in q else None
                hits = [k for k, v in self.res.items()
                        if k.startswith(p + "/") and (not tys or v["ty"] in tys)]   # cra 刻意忽略
                hits.sort(key=lambda k: self.res[k]["attrs"]["ct"])
                if lim is not None:
                    hits = hits[:lim]
                return 2000, {"m2m:uril": hits}
            r = self.res[p]
            return 2000, {SHORT[r["ty"]]: r["attrs"]}

    def create(self, parent, ty, body):
        if ty not in PREFIX:
            return 4000, {"m2m:dbg": f"unsupported ty={ty}"}
        attrs = dict(next(iter(body.values()), {}))
        with self.lock:
            if parent not in self.res:
                return 4004, {"m2m:dbg": "Cannot find parent resource"}
            self.counter += 1
            ri = f"{PREFIX[ty]}-{self.counter}"
            rn = attrs.get("rn") or f"{PREFIX[ty]}_{self.counter}"
            path = f"{parent}/{rn}"
            if path in self.res:
                return 4105, {"m2m:dbg": "Name already present in the parent collection."}
            attrs.update({"ri": f"/{self.cse_id}/{ri}", "rn": rn, "ty": ty, "pi": parent, "ct": _now(), "lt": _now()})
            if ty == 4:
                attrs.setdefault("cs", len(str(attrs.get("con", ""))))
        if ty == 23:
            for nu in attrs.get("nu", []):
                if nu.startswith("http"):
                    ok = self._send_notify(nu, {"m2m:sgn": {"m2m:vrq": True, "m2m:sud": False}})
                    if not ok:
                        return 5204, {"m2m:dbg": "Error during the verification request"}
            attrs["nfn"] = 0
        with self.lock:
            self.res[path] = {"ty": ty, "attrs": attrs}
            if ty == 15:
                self.res[path + "/pcu"] = {"ty": 15, "attrs": {"rn": "pcu"}}
        if ty == 4:
            self._fanout(parent, attrs)
        return 2001, {SHORT[ty]: attrs}

    def delete(self, p):
        with self.lock:
            if p not in self.res or p == self.base:
                return 4004, {"m2m:dbg": "Resource not found"}
            for k in [k for k in self.res if k == p or k.startswith(p + "/")]:
                del self.res[k]
        return 2002, None

    # ── 通知 ──
    def _fanout(self, cnt_path, cin_attrs):
        with self.lock:
            subs = [(k, v) for k, v in self.res.items()
                    if v["ty"] == 23 and k.rsplit("/", 1)[0] == cnt_path]
        for sub_path, sub in subs:
            # 與 OM2M 1.4.1 實際送出的格式一致：內層鍵都帶 m2m: 前綴
            payload = {"m2m:sgn": {"m2m:nev": {"m2m:rep": {"m2m:cin": cin_attrs}, "m2m:net": 3},
                                   "m2m:sur": sub["attrs"]["ri"]}}
            for nu in sub["attrs"].get("nu", []):
                threading.Thread(target=self._notify_and_count, args=(sub_path, nu, payload), daemon=True).start()

    def _notify_and_count(self, sub_path, nu, payload):
        ok = self._send_notify(nu, payload) if nu.startswith("http") else False
        with self.lock:
            sub = self.res.get(sub_path)
            if not sub:
                return
            if ok:
                sub["attrs"]["nfn"] = 0
                return
            sub["attrs"]["nfn"] += 1
            if sub["attrs"]["nfn"] > self.limit:
                del self.res[sub_path]

    @staticmethod
    def _send_notify(url, payload) -> bool:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-M2M-Origin": "/in-cse"})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                rsc = r.headers.get("X-M2M-RSC")
                return rsc == "2000" if rsc else r.status == 200
        except (urllib.error.URLError, OSError):
            return False


if __name__ == "__main__":
    m = MockCSE(port=8080)
    print("mock CSE on", m.url)
    m.srv.serve_forever()
