"""感測器模擬：兩個電表、兩個溫溼度計，各用自己的 AE-ID 寫進 MN-CSE。

  MN_URL=http://mn-cse:8282 python3 ae/sensors.py                                  # 平常：每分鐘一筆，偶爾超標
  MN_URL=... python3 ae/sensors.py --only AE-PowerMeter-F1-01 --interval 5 --over-prob 1   # 實驗：每 5 秒一筆超標
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time

from om2m import CSE, TY_CIN
from setup_tree import METERS, SENSORS

ENERGY_EVERY = 900   # 秒


def put(cse: CSE, rn: str, cnt: str, con: dict) -> None:
    r = cse.create(f"{rn}/{cnt}", TY_CIN, {"cnf": "application/json", "con": json.dumps(con)}, origin=SENSORS[rn])
    if not r.ok:
        print(f"{rn}/{cnt} 寫入失敗：rsc={r.rsc} {r.error or ''}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=60)
    ap.add_argument("--over-prob", type=float, default=0.02, help="每筆功率超過 5000 W 的機率")
    ap.add_argument("--only", choices=SENSORS, help="只模擬這一個裝置")
    ap.add_argument("--count", type=int, default=0, help="寫幾輪後結束，0 是一直跑")
    a = ap.parse_args()
    cse = CSE(os.environ["MN_URL"], "mn-cse", "mn-name", "", log=None)
    devices = [a.only] if a.only else list(SENSORS)
    kwh = {}
    for rn in METERS:   # 重開後接著累積
        last = cse.retrieve(f"{rn}/ENERGY/la", origin=SENSORS[rn])
        kwh[rn] = json.loads(last.res()["con"])["energy_kwh"] if last.ok else 0.0
    n, t0 = 0, time.monotonic()
    next_energy = t0 + ENERGY_EVERY
    while not a.count or n < a.count:
        for rn in devices:
            if rn in METERS:
                over = random.random() < a.over_prob
                w = round(random.uniform(5100, 6500) if over else random.uniform(1500, 4500))
                kwh[rn] += w * a.interval / 3.6e6
                put(cse, rn, "DATA", {"t": time.time(), "power_w": w})
            else:
                put(cse, rn, "DATA", {"t": time.time(), "temp_c": round(random.uniform(22, 28), 1),
                                      "rh": round(random.uniform(45, 70), 1)})
        if time.monotonic() >= next_energy:
            next_energy += ENERGY_EVERY
            for rn in set(devices) & set(METERS):
                put(cse, rn, "ENERGY", {"t": time.time(), "energy_kwh": round(kwh[rn], 3)})
        n += 1
        time.sleep(max(0, t0 + n * a.interval - time.monotonic()))


if __name__ == "__main__":
    main()
