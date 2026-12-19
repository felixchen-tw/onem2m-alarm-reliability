"""告警規則 AE：收電表 DATA 的通知，功率超過門檻就寫一筆進 ALARM（附序號與產生時間）。

門檻放在這裡判斷，因為 oneM2M 的 eventNotificationCriteria 不能比較內容數值。
訂閱由 setup_tree.py 建立，nu 的路徑就是電表的 AE 名稱。

  MN_URL=http://mn-cse:8282 python3 ae/alarm_rule.py
"""
from __future__ import annotations

import json
import os
import queue
import time

from om2m import CSE, TY_CIN
from receiver import NotificationReceiver

ALARM = "AE-AlarmRule/ALARM"


def last_seq(cse: CSE) -> int:
    """接續 ALARM 裡最後一筆的序號；CSE 還沒好就一直等，免得序號從頭來過。"""
    while True:
        r = cse.retrieve(f"{ALARM}/la")
        if r.ok:
            return json.loads(r.res()["con"])["seq"]
        if cse.exists(ALARM) and r.rsc == 4004:   # container 在、裡面是空的
            return 0
        time.sleep(2)


def main() -> None:
    threshold = float(os.environ.get("POWER_THRESHOLD_W", "5000"))
    cse = CSE(os.environ["MN_URL"], "mn-cse", "mn-name", "CAlarmRule", log=None)
    events: queue.Queue = queue.Queue()
    NotificationReceiver(port=9000, on_event=events.put).start()   # 先開接收器，setup_tree.py 建訂閱時要能驗證
    seq = last_seq(cse)
    print(f"告警規則啟動，門檻 {threshold:g} W，接續序號 {seq}", flush=True)
    while True:
        ev = events.get()
        if ev["verification"] or not ev["resource"]:
            continue
        try:
            w = json.loads(ev["resource"]["con"])["power_w"]
        except (KeyError, TypeError, ValueError):
            print(f"看不懂的資料，略過：{ev['resource']}", flush=True)
            continue
        if w <= threshold:
            continue
        seq += 1
        con = {"seq": seq, "t_gen": time.time(), "src": ev["path"].strip("/"),
               "metric": "power_w", "value": w, "threshold": threshold}
        while not (r := cse.create(ALARM, TY_CIN, {"cnf": "application/json", "con": json.dumps(con)})).ok:
            print(f"寫 ALARM 失敗，1 秒後重試：rsc={r.rsc} {r.error or ''}", flush=True)
            time.sleep(1)
        print(json.dumps(con), flush=True)


if __name__ == "__main__":
    main()
