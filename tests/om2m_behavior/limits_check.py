"""實測 OM2M 有沒有真的執行 container 的 mbs、mia，以及訂閱的 exc。

原始碼看起來這三個值只會被存下來（新增 contentInstance 時只檢查 mni，送通知時也沒有遞減 exc），
這支用一個暫時的 container 實際試，結束時刪掉。要用管理者身分，在 Mini PC 上跑：

  set -a; . deploy/mn-cse/.env; set +a
  MN_URL=http://<Mini PC 的 Tailscale IP>:8282 RECV_HOST=<同一個 IP> python3 tests/om2m_behavior/limits_check.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ae"))
from om2m import CSE, TY_CIN, TY_CNT, TY_SUB  # noqa: E402
from receiver import NotificationReceiver  # noqa: E402

mn = CSE(os.environ["MN_URL"], "mn-cse", "mn-name", os.environ["OM2M_CSE_ADMIN"], timeout=15, log=None)
T = "limits-test"
events: list = []


def cnt() -> dict:
    return mn.retrieve(T).res()


def put(n: int, size: int = 10) -> int | None:
    return mn.create(T, TY_CIN, {"con": json.dumps({"n": n, "pad": "x" * size})}).rsc


result = {}
mn.delete(T)
assert mn.create("", TY_CNT, {"rn": T, "mbs": 200, "mia": 5}).ok, "建不了測試用的 container"
try:
    # mbs：上限 200 位元組，寫 4 筆約 80 位元組的
    rscs = [put(i, 60) for i in range(4)]
    c = cnt()
    result["mbs"] = {"mbs": c.get("mbs"), "cbs": c.get("cbs"), "cni": c.get("cni"), "rsc": rscs,
                     "enforced": (c.get("cbs") or 0) <= 200}
    # mia：5 秒，等 10 秒看舊的還在不在
    time.sleep(10)
    c = cnt()
    result["mia"] = {"mia": c.get("mia"), "cni_after_10s": c.get("cni"), "enforced": c.get("cni") == 0}
    # exc：設 2，寫 4 筆，看收到幾則通知、訂閱還在不在
    port = 9096
    NotificationReceiver(bind="0.0.0.0", port=port, on_event=events.append).start()
    r = mn.create(T, TY_SUB, {"rn": "sub-exc", "nu": [f"http://{os.environ['RECV_HOST']}:{port}/"],
                              "nct": 1, "enc": {"net": [3]}, "exc": 2})
    if not r.ok:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        print("container 還在嗎：", mn.retrieve(T).rsc)
        sys.exit(f"建不了訂閱：{r.rsc} {r.body}")
    for i in range(4):
        put(100 + i)
        time.sleep(1)
    time.sleep(3)
    notes = [e for e in events if not e["verification"] and e["resource"]]
    sub = mn.retrieve(f"{T}/sub-exc")
    result["exc"] = {"exc": 2, "notifications": len(notes), "sub_still_exists": sub.ok,
                     "exc_after": sub.res().get("exc") if sub.ok else None,
                     "enforced": len(notes) <= 2 and not sub.ok}
finally:
    mn.delete(T)
print(json.dumps(result, ensure_ascii=False, indent=1))
