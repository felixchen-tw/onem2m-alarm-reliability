"""極簡 oneM2M HTTP 客戶端（只用標準函式庫，Termux 也能跑）。

OM2M 的路徑格式：  http://<host>:<port>/~/<cse-id>/<cse-name>/<AE>/<CNT>
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# oneM2M 資源型別（ty）
TY_ACP, TY_AE, TY_CNT, TY_CIN, TY_CSE = 1, 2, 3, 4, 5
TY_PCH, TY_SUB = 15, 23

SHORT_NAME = {TY_ACP: "m2m:acp", TY_AE: "m2m:ae", TY_CNT: "m2m:cnt", TY_CIN: "m2m:cin",
              TY_SUB: "m2m:sub", TY_PCH: "m2m:pch"}


def load_env(path: str | os.PathLike | None = None) -> dict[str, str]:
    """讀 .env（KEY=VALUE），環境變數優先。找不到檔案就只用環境變數。"""
    env: dict[str, str] = {}
    if path is None:
        here = Path(__file__).resolve()
        for parent in [here.parent, *here.parents]:
            if (parent / ".env").exists():
                path = parent / ".env"
                break
    if path and Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k in env or k.startswith(("CSE_", "RECEIVER_", "OM2M_"))})
    return env


@dataclass
class Resp:
    http: int                 # HTTP 狀態碼
    rsc: int | None           # oneM2M 回應碼（X-M2M-RSC）
    body: dict | str | None
    elapsed_ms: float
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.rsc is not None and 2000 <= self.rsc < 3000

    def res(self) -> dict:
        """取出 {"m2m:xxx": {...}} 裡面那層。"""
        if isinstance(self.body, dict) and len(self.body) == 1:
            v = next(iter(self.body.values()))
            if isinstance(v, dict):
                return v
        return self.body if isinstance(self.body, dict) else {}

    def summary(self) -> dict:
        return {"http": self.http, "rsc": self.rsc, "elapsed_ms": round(self.elapsed_ms, 1),
                "error": self.error,
                "body": self.body if not isinstance(self.body, str) else self.body[:300]}


@dataclass
class CSE:
    url: str = "http://127.0.0.1:8080"
    cse_id: str = "in-cse"
    cse_name: str = "in-name"
    origin: str = "admin:admin"
    timeout: float = 10.0
    log: list | None = field(default_factory=list)   # 所有請求紀錄，方便寫進結果；長時間執行的 AE 設成 None 不記
    # 有收到回應的請求數、HTTP 請求加回應的位元組（起始行、標頭、內容；不含 TCP/IP）
    traffic: dict = field(default_factory=lambda: {"requests": 0, "bytes": 0})

    @classmethod
    def from_env(cls, env: dict[str, str]) -> "CSE":
        return cls(url=env.get("CSE_URL", cls.url).rstrip("/"),
                   cse_id=env.get("CSE_ID", cls.cse_id),
                   cse_name=env.get("CSE_NAME", cls.cse_name),
                   origin=env.get("CSE_ORIGINATOR", cls.origin))

    # ── 路徑 ──
    @property
    def base(self) -> str:
        return f"/{self.cse_id}/{self.cse_name}"

    def _full(self, path: str) -> str:
        """path 可以是 'AE/CNT'（相對 CSEBase）、''（CSEBase 本身）或 '/in-cse/...'（SP-relative，例如 Discovery 回傳的 URI）。"""
        if path.startswith("http"):
            return path
        if path.startswith("/"):
            rel = path
        elif path == "":
            rel = self.base
        else:
            rel = f"{self.base}/{path}"
        return f"{self.url}/~{rel}"

    # ── 基本操作 ──
    def request(self, method: str, path: str, *, ty: int | None = None, body: dict | None = None,
                query: dict | None = None, origin: str | None = None, timeout: float | None = None) -> Resp:
        url = self._full(path)
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query, doseq=True)
        headers = {"X-M2M-Origin": origin or self.origin, "X-M2M-RI": uuid.uuid4().hex[:12],
                   "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json" + (f";ty={ty}" if ty else "")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                status, hdrs, raw = r.status, r.headers, r.read()
            err = None
        except urllib.error.HTTPError as e:
            status, hdrs, raw, err = e.code, e.headers, e.read(), None
        except (urllib.error.URLError, OSError) as e:
            resp = Resp(0, None, None, (time.perf_counter() - t0) * 1000, error=repr(e))
            if self.log is not None:
                self.log.append({"method": method, "url": url, **resp.summary()})
            return resp
        elapsed = (time.perf_counter() - t0) * 1000
        sent = len(f"{method} {url} HTTP/1.1\r\n") + sum(len(k) + len(v) + 4 for k, v in headers.items()) + len(data or b"")
        self.traffic["requests"] += 1
        self.traffic["bytes"] += sent + len(str(hdrs or "")) + len(raw or b"")
        rsc_h = hdrs.get("X-M2M-RSC") if hdrs else None
        text = raw.decode("utf-8", "replace") if raw else ""
        try:
            parsed: dict | str | None = json.loads(text) if text else None
        except json.JSONDecodeError:
            parsed = text
        resp = Resp(status, int(rsc_h) if rsc_h and rsc_h.isdigit() else None, parsed, elapsed, err)
        if self.log is not None:
            self.log.append({"method": method, "url": url, **resp.summary()})
        return resp

    def create(self, parent: str, ty: int, attrs: dict, **kw) -> Resp:
        return self.request("POST", parent, ty=ty, body={SHORT_NAME[ty]: attrs}, **kw)

    def retrieve(self, path: str, **kw) -> Resp:
        return self.request("GET", path, **kw)

    def delete(self, path: str, **kw) -> Resp:
        return self.request("DELETE", path, **kw)

    def update(self, path: str, ty: int, attrs: dict, **kw) -> Resp:
        return self.request("PUT", path, body={SHORT_NAME[ty]: attrs}, **kw)

    # ── 便利函式 ──
    def discover(self, path: str, origin: str | None = None, **filters) -> Resp:
        q = {"fu": 1, **filters}
        return self.retrieve(path, query=q, origin=origin)

    def exists(self, path: str) -> bool | None:
        r = self.retrieve(path)
        if r.rsc == 4004 or r.http == 404:
            return False
        if r.ok:
            return True
        return None   # 判斷不了（例如 CSE 掛了）


def uril(resp: Resp) -> list[str]:
    """Discovery 回應的 URI 清單。OM2M 是 {"m2m:uril": [...]}，也可能是以空白分隔的字串。"""
    if not isinstance(resp.body, dict):
        return []
    v = resp.body.get("m2m:uril", [])
    if isinstance(v, str):
        return v.split()
    if isinstance(v, dict):   # 少數版本包一層
        v = v.get("uril", [])
    return list(v)
