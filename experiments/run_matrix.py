"""實驗執行器：做法 × 斷線情境 × 斷線時長 × 重複次數，一組一組跑，結果寫成 CSV。

在 Mac 上跑，告警 App 也跑在這台；感測器和斷線透過 SSH 在 Mini PC 上執行。
每組的流程：開 App → 每 5 秒產生一筆告警 → 第 20 秒起斷線 → 恢復後再產生 30 秒 → 等 90 秒讓晚到的通知進來 → 關 App、算指標。

  python3 experiments/run_matrix.py --reps 1                      # 跑一輪
  python3 experiments/run_matrix.py --reps 5                      # 完整矩陣，已經跑完的組會跳過
  python3 experiments/run_matrix.py --only direct-uplink-30 --reps 1   # 只跑某幾組（逗號分隔）

原始紀錄在 experiments/raw/<組名>/（不進 git），每組一列摘要寫進 experiments/results/summary.csv。
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ae"))
from om2m import CSE, load_env  # noqa: E402

MODES = ("direct", "mailbox", "discovery")
PORT = {"direct": 9091, "mailbox": 9092, "discovery": 9093}
DURATIONS = (30, 60, 300)
PRE, POST, LATE, EVERY = 20, 30, 90, 5     # 秒：斷線前、恢復後產生告警的時間，等晚到通知的時間，告警間隔
METER = "AE-PowerMeter-F2-01"
SSH = ["ssh", "-o", "BatchMode=yes", "mini-pc-om2m"]
RAW, SUMMARY = ROOT / "experiments/raw", ROOT / "experiments/results/summary.csv"
FIELDS = ["run", "rep", "mode", "scenario", "outage_s", "generated", "received", "missing", "dup",
          "recovery_s", "lat_p50_ms", "lat_p95_ms", "started",
          "app_s", "out_req", "out_bytes", "notify_req", "notify_bytes"]


def runs(reps: int):
    for rep in range(1, reps + 1):
        for mode in MODES:
            yield f"{mode}-normal-0-r{rep}", rep, mode, "normal", 0
            for scenario in ("app", "uplink"):
                for d in DURATIONS:
                    yield f"{mode}-{scenario}-{d}-r{rep}", rep, mode, scenario, d


def last_seq(mn: CSE) -> int:
    r = mn.retrieve("AE-AlarmRule/ALARM/la")
    return json.loads(r.res()["con"])["seq"] if r.ok else 0


def pct(xs: list[float], p: float) -> float | str:
    if not xs:
        return ""
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(p * len(xs)))] * 1000)


def summarize(run: str, rep: int, mode: str, scenario: str, outage: int, lo: int, hi: int,
              log: Path, fault: list[dict], started: float) -> dict:
    """lo、hi 是這組前後 ALARM 的最新序號，這組產生的就是 lo+1 到 hi。"""
    recs = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()]
    first = {}
    for r in recs:
        if "seq" in r and not r["dup"] and lo < r["seq"] <= hi:
            first[r["seq"]] = r
    gen = set(range(lo + 1, hi + 1))
    cut = next((f["t"] for f in fault if f["event"] in ("cut", "cut-app")), None)
    back = next((f["t"] for f in fault if f["event"] == "restore"), None)
    during = [r for r in first.values() if cut and cut <= r["t_gen"] <= back]
    outside = [r["t"] - r["t_gen"] for r in first.values() if r not in during]
    missing = len(gen - set(first))
    tr = next((r for r in recs if r.get("event") == "traffic"), {})
    return {"run": run, "rep": rep, "mode": mode, "scenario": scenario, "outage_s": outage,
            "generated": len(gen), "received": len(first), "missing": missing,
            "dup": sum(1 for r in recs if r.get("dup") and lo < r.get("seq", 0) <= hi),
            # 斷線中產生的告警全部到齊，才算得出補齊時間
            "recovery_s": round(max(r["t"] for r in during) - back, 2) if during and not missing and back else "",
            "lat_p50_ms": pct(outside, 0.5), "lat_p95_ms": pct(outside, 0.95), "started": round(started),
            # App 這一側整段執行（含建立、刪除訂閱）的流量；12/22 之前的紀錄沒有，留空
            "app_s": PRE + outage + POST + LATE if tr else "", "out_req": tr.get("out", ""),
            "out_bytes": tr.get("out_bytes", ""), "notify_req": tr.get("notify", ""), "notify_bytes": tr.get("notify_bytes", "")}


def run_one(run: str, rep: int, mode: str, scenario: str, outage: int, mn: CSE) -> dict:
    d = RAW / run
    d.mkdir(parents=True, exist_ok=True)
    log = d / "app.jsonl"
    log.unlink(missing_ok=True)
    span = PRE + outage + POST
    cmd = [sys.executable, "-u", str(ROOT / "ae/alarm_app.py"), "--mode", mode, "--name", f"exp-{mode}",
           "--port", str(PORT[mode]), "--log", str(log), "--duration", str(span + LATE)]
    if scenario == "app" and mode == "mailbox":   # 信箱在 VPS，Mini PC 擋不到 App 去拿信的那一段
        cmd += ["--offline", f"{PRE}:{outage}"]
    lo = last_seq(mn)
    started = time.time()
    app = subprocess.Popen(cmd, stdout=(d / "app.out").open("w"), stderr=subprocess.STDOUT, text=True)
    while "App 啟動" not in (d / "app.out").read_text(encoding="utf-8"):
        if app.poll() is not None:
            raise RuntimeError(f"{run}：App 沒有啟動，看 {d / 'app.out'}")
        time.sleep(0.2)
    fault_out: list[str] = []
    if scenario != "normal":
        what = "cut-app" if scenario == "app" else "cut"
        def inject():
            time.sleep(PRE)
            p = subprocess.run(SSH + [f"cd ~/onem2m && fault-injection/uplink.sh {what} {outage}"],
                               capture_output=True, text=True)
            fault_out.append(p.stdout)
        th = threading.Thread(target=inject, daemon=True)
        th.start()
    subprocess.run(SSH + [f"cd ~/onem2m/deploy/mn-cse && docker compose run --rm -T sensors python -B /ae/sensors.py "
                          f"--only {METER} --interval {EVERY} --over-prob 1 --count {span // EVERY}"],
                   capture_output=True, text=True)
    if scenario != "normal":
        th.join()
    app.wait()
    hi = last_seq(mn)
    fault = [json.loads(l) for l in "".join(fault_out).splitlines() if l.startswith("{")]
    (d / "fault.json").write_text(json.dumps(fault), encoding="utf-8")
    if scenario != "normal" and not any(f["event"] == "restore" for f in fault):
        raise RuntimeError(f"{run}：沒有看到恢復紀錄，先到 Mini PC 跑 uplink.sh status 確認")
    return summarize(run, rep, mode, scenario, outage, lo, hi, log, fault, started)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--only", help="只跑這些組，用組名去掉 -r<次> 的部分，逗號分隔")
    ap.add_argument("--out", type=Path, default=SUMMARY, help="摘要 CSV，預設 experiments/results/summary.csv")
    a = ap.parse_args()
    out = a.out
    global RAW
    if out.resolve() != SUMMARY:   # 另一份摘要的原始紀錄放子資料夾，不蓋掉主實驗的
        RAW = RAW / out.stem
    if out.exists() and next(csv.reader(out.open())) != FIELDS:
        sys.exit(f"{out} 的欄位跟這版執行器不同，換一個 --out")
    env = load_env()
    mn = CSE(env["MN_URL"], "mn-cse", "mn-name", "CAlarmApp", timeout=5, log=None)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {r["run"] for r in csv.DictReader(out.open())} if out.exists() else set()
    only = set(a.only.split(",")) if a.only else None
    todo = [r for r in runs(a.reps) if r[0] not in done and (not only or r[0].rsplit("-r", 1)[0] in only)]
    print(f"要跑 {len(todo)} 組，跳過已完成的 {len(done)} 組", flush=True)
    # 背景的感測器會隨機產生告警，實驗期間先停掉，結束再開回來
    subprocess.run(SSH + ["cd ~/onem2m/deploy/mn-cse && docker compose stop sensors"], capture_output=True)
    try:
        for i, r in enumerate(todo, 1):
            t = time.time()
            row = run_one(*r, mn)
            new = not out.exists()
            with out.open("a", newline="") as f:
                w = csv.DictWriter(f, FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
            print(f"[{i}/{len(todo)}] {r[0]}：產生 {row['generated']}、漏 {row['missing']}、重複 {row['dup']}、"
                  f"補齊 {row['recovery_s'] or '-'} 秒（{time.time() - t:.0f} 秒）", flush=True)
    finally:
        subprocess.run(SSH + ["cd ~/onem2m && fault-injection/uplink.sh restore; "
                              "cd deploy/mn-cse && docker compose start sensors"], capture_output=True)


if __name__ == "__main__":
    main()
