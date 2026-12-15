"""信箱轉寫 AE（跑在 VPS）：IN-CSE 把 MN-CSE 的告警通知轉到這裡，這裡寫進 App 的 MAILBOX container。

OM2M 的 pollingChannel 不能長輪詢，也不會把通知存成資源，所以要有這一段轉寫。

  IN_URL=http://in-cse:8080 python3 ae/mailbox.py
"""
from __future__ import annotations

import json
import os
import queue
import time

from om2m import CSE, TY_CIN
from receiver import NotificationReceiver


def main() -> None:
    cse = CSE(os.environ["IN_URL"], "in-cse", "in-name", "CMailbox", log=None)
    events: queue.Queue = queue.Queue()
    NotificationReceiver(port=9000, on_event=events.put).start()
    print("信箱轉寫啟動", flush=True)
    while True:
        ev = events.get()
        res = ev["resource"]
        if ev["verification"] or not res:
            continue
        # key 是告警在 MN-CSE 上的資源名稱，App 用它去重
        body = {"cnf": "application/json", "con": json.dumps({"key": res["rn"], "con": res["con"]})}
        # shortcut: 還沒寫進去的告警只在記憶體裡，這支程式當掉就會掉；真的遇到再改成寫完才回 200
        while not (r := cse.create("AE-AlarmApp/MAILBOX", TY_CIN, body)).ok:
            print(f"寫 MAILBOX 失敗，1 秒後重試：rsc={r.rsc} {r.error or ''}", flush=True)
            time.sleep(1)


if __name__ == "__main__":
    main()
