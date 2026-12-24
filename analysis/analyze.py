"""從實驗摘要算出各做法的指標，並畫出報告與簡報用的圖。

  python3 analysis/analyze.py

讀 experiments/results/summary.csv（5 輪 105 組）和 traffic.csv，
輸出 analysis/tables/by_condition.csv 與 analysis/figures/*.png。需要 matplotlib，只在 Mac 上跑。
"""
from __future__ import annotations

import csv
import statistics as st
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "experiments/results"
OUT, FIG = ROOT / "analysis/tables", ROOT / "analysis/figures"
MODES = {"direct": "直接通知", "mailbox": "輪詢信箱", "discovery": "Discovery 補回"}
SCEN = {"app": "App 端斷線", "uplink": "場域上行斷線"}
COLOR = {"direct": "#257de0", "mailbox": "#f47230", "discovery": "#00b894"}   # 預設色盤前三格，已驗證
STARTUP_KB = 105   # 每種做法啟動時列 ALARM、MAILBOX 各一次當基準，見 experiments/README.md

plt.rcParams.update({"font.family": ["PingFang TC", "Heiti TC", "Microsoft JhengHei", "Arial Unicode MS"], "font.size": 11, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": "#888", "axes.labelcolor": "#333",
                     "xtick.color": "#555", "ytick.color": "#555", "figure.dpi": 100, "savefig.dpi": 200})


def num(x: str) -> float | None:
    return float(x) if x != "" else None


def by_condition() -> list[dict]:
    g = defaultdict(list)
    for r in csv.DictReader((RES / "summary.csv").open()):
        g[(r["mode"], r["scenario"], int(r["outage_s"]))].append(r)
    rows = []
    for (mode, scen, out), rs in sorted(g.items()):
        loss = [int(r["missing"]) / int(r["generated"]) for r in rs]
        rec = [v for r in rs if (v := num(r["recovery_s"])) is not None]
        rows.append({"mode": mode, "scenario": scen, "outage_s": out, "runs": len(rs),
                     "generated": int(rs[0]["generated"]),
                     "loss_pct_mean": round(100 * st.mean(loss), 1),
                     "loss_pct_min": round(100 * min(loss), 1), "loss_pct_max": round(100 * max(loss), 1),
                     # 5 次裡的中位數和最大值；樣本太少，不另外算 p95
                     "recovery_s_median": round(st.median(rec), 2) if rec else "",
                     "recovery_s_max": round(max(rec), 2) if rec else "",
                     "lat_p50_ms_median": st.median(float(r["lat_p50_ms"]) for r in rs),
                     "lat_p95_ms_median": st.median(float(r["lat_p95_ms"]) for r in rs),
                     "dup_mean": round(st.mean(int(r["dup"]) for r in rs), 1)})
    return rows


def fig_loss(rows: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    w = 0.26
    for ax, scen in zip(axes, SCEN):
        for i, mode in enumerate(MODES):
            for j, out in enumerate((30, 60, 300)):
                r = next(r for r in rows if (r["mode"], r["scenario"], r["outage_s"]) == (mode, scen, out))
                x, v = j + (i - 1) * w, r["loss_pct_mean"]
                ax.bar(x, v, w - 0.03, color=COLOR[mode], label=MODES[mode] if j == 0 else None)
                ax.text(x, v + 1.5, f"{v:.0f}", ha="center", va="bottom", fontsize=9, color="#333")
        ax.set_title(SCEN[scen], fontsize=12, loc="left")
        ax.set_xticks([0, 1, 2], ["30 秒", "1 分鐘", "5 分鐘"])
        ax.set_xlabel("斷線時長")
        ax.grid(axis="y", color="#e5e5e5")
        ax.set_axisbelow(True)
    axes[0].set_ylabel("漏接率（%）")
    axes[0].set_ylim(0, 80)
    axes[0].legend(frameon=False, loc="upper left")
    fig.suptitle("斷線多久會開始漏接（每組 5 次平均）", x=0.01, ha="left", fontsize=13)
    fig.tight_layout()
    fig.savefig(FIG / "loss_rate.png")


def fig_recovery(rows: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    w = 0.26
    for ax, scen in zip(axes, SCEN):
        for i, mode in enumerate(MODES):
            for j, out in enumerate((30, 60, 300)):
                r = next(r for r in rows if (r["mode"], r["scenario"], r["outage_s"]) == (mode, scen, out))
                x = j + (i - 1) * w
                if r["recovery_s_median"] == "":
                    ax.text(x, 1, "漏接", ha="center", va="bottom", fontsize=9, color="#555", rotation=90)
                    continue
                ax.bar(x, r["recovery_s_median"], w - 0.03, color=COLOR[mode],
                       label=MODES[mode] if j == 0 else None)
                ax.plot([x, x], [r["recovery_s_median"], r["recovery_s_max"]], color="#555", lw=1)
        ax.set_title(SCEN[scen], fontsize=12, loc="left")
        ax.set_xticks([0, 1, 2], ["30 秒", "1 分鐘", "5 分鐘"])
        ax.set_xlabel("斷線時長")
        ax.grid(axis="y", color="#e5e5e5")
        ax.set_axisbelow(True)
    axes[0].set_ylabel("恢復後幾秒補齊")
    axes[1].legend(frameon=False, loc="upper right")
    fig.suptitle("恢復連線後多久收齊（長條是 5 次中位數，細線到最大值；直接通知是靠 TCP 重試晚到）", x=0.01, ha="left", fontsize=13)
    fig.tight_layout()
    fig.savefig(FIG / "recovery.png")


def fig_traffic() -> list[dict]:
    rows = []
    for r in csv.DictReader((RES / "traffic.csv").open()):
        kb = (int(r["out_bytes"]) + int(r["notify_bytes"])) / 1000
        rows.append({"mode": r["mode"], "scenario": r["scenario"], "kb": round(kb), "kb_no_startup": round(kb - STARTUP_KB),
                     "missing": int(r["missing"]), "generated": int(r["generated"])})
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    for ax, (scen, title) in zip(axes, (("normal", "正常 140 秒（10 筆告警）"), ("uplink", "場域上行斷 5 分鐘，共 440 秒（70 筆）"))):
        pts = [r for r in rows if r["scenario"] == scen]
        for i, r in enumerate(pts):
            ax.bar(i, r["kb"], 0.6, color=COLOR[r["mode"]])
            note = f"{r['kb']} KB" + (f"\n漏 {r['missing']} 筆" if r["missing"] else "")
            ax.text(i, r["kb"] + 15, note, ha="center", va="bottom", fontsize=9, color="#333")
        ax.axhline(STARTUP_KB, color="#888", lw=1, ls="--")
        ax.set_xticks(range(len(pts)), [MODES[r["mode"]] for r in pts])
        ax.set_title(title, fontsize=12, loc="left")
        ax.grid(axis="y", color="#e5e5e5")
        ax.set_axisbelow(True)
    axes[0].set_ylabel("App 這一側的流量（KB）")
    axes[0].set_ylim(0, 1300)
    fig.suptitle("額外流量（每種只量 1 次；虛線是啟動時列基準清單的 105 KB）", x=0.01, ha="left", fontsize=13)
    fig.tight_layout()
    fig.savefig(FIG / "traffic.png")
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    rows = by_condition()
    with (OUT / "by_condition.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    fig_loss(rows)
    fig_recovery(rows)
    tr = fig_traffic()
    with (OUT / "traffic.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, tr[0].keys())
        w.writeheader()
        w.writerows(tr)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
