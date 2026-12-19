#!/usr/bin/env python3
"""OM2M 行為實測：通知目標收不到時，OM2M 實際怎麼做？

測項
  T0 環境         CSEBase 可達、記錄版本資訊
  T1 基準         接收端正常時，通知是否送達、延遲多少
  T2 連續失敗     接收端離線（連線被拒）/ 回 204 / 回 500 時：會不會重送？第幾次失敗後刪除訂閱？恢復後呢？
                  另跑一次「關閉 socket」：WSL mirrored 網路下不回 RST，只當封包遲到的觀察
  T3 短暫斷線     失敗次數低於刪除門檻：訂閱還在，但斷線期間的通知會不會補送？
  T4 pn 補送      subscription 設 pendingNotification（1=sendLatest、2=sendAllPending）恢復後有沒有補送
  每個測項用自己的 container（ALARM-<測項>），測完刪掉，避免前一項的訂閱收到後面的告警。
  T5 pollingChannel  ty=15 能不能建立、pollingChannelURI 能不能長輪詢、通知會不會進 pollingChannel
  T6 Discovery    fu=1&ty=4 能不能列出告警、cra（createdAfter）與 lim 有沒有生效

用法
  python3 run_behavior_tests.py                 # 讀 .env，打真的 OM2M
  python3 run_behavior_tests.py --mock          # 用內建模擬 CSE 驗證腳本本身
  python3 run_behavior_tests.py --only T2,T4    # 只跑部分測項
  python3 run_behavior_tests.py --keep          # 不刪測試資源，方便到 OM2M 網頁介面看
結果寫到 results/<時間>/：result.json（完整紀錄）、summary.md（對照表）、notifications.jsonl
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "ae")]

from om2m import CSE, TY_AE, TY_CIN, TY_CNT, TY_PCH, TY_SUB, Resp, load_env, uril  # noqa: E402
from receiver import NotificationReceiver  # noqa: E402

HERE = Path(__file__).resolve().parent


class Runner:
    def __init__(self, cse: CSE, rx: NotificationReceiver, rx_base_url: str, limit: int,
                 settle: float, wait: float, keep: bool, mock: bool):
        self.cse, self.rx, self.rx_url = cse, rx, rx_base_url.rstrip("/")
        self.limit, self.settle, self.wait, self.keep, self.mock = limit, settle, wait, keep, mock
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        self.ae = f"BehavTest-{stamp}"
        self.cnt = f"{self.ae}/ALARM"          # 目前測項的 container，run() 逐項切換
        self.results: dict[str, dict] = {}

    # ── 共用步驟 ──
    def log(self, msg: str) -> None:
        print(f"  {datetime.now().strftime('%H:%M:%S')} {msg}", flush=True)

    def setup(self) -> None:
        r = self.cse.create("", TY_AE, {"rn": self.ae, "api": "Nbehavior-test", "rr": False,
                                        "lbl": ["onem2m-alarm-reliability", "behavior-test"]})
        if not r.ok:
            raise RuntimeError(f"建立 AE 失敗：{r.summary()}")
        self.log(f"建立測試 AE：{self.ae}")

    def use_container(self, key: str) -> None:
        rn = f"ALARM-{key}"
        r = self.cse.create(self.ae, TY_CNT, {"rn": rn, "mni": 1000})
        if not r.ok:
            raise RuntimeError(f"建立 {rn} container 失敗：{r.summary()}")
        self.cnt = f"{self.ae}/{rn}"

    def drop_container(self) -> None:
        if not self.keep:
            self.cse.delete(self.cnt)

    def teardown(self) -> None:
        if self.keep:
            self.log(f"--keep：保留 {self.ae}")
            return
        r = self.cse.delete(self.ae)
        self.log(f"刪除測試 AE：rsc={r.rsc}")

    def new_sub(self, rn: str, tag: str, extra: dict | None = None, nu: list[str] | None = None) -> Resp:
        attrs = {"rn": rn, "nu": nu or [f"{self.rx_url}/{tag}"], "nct": 1, "enc": {"net": [3]}}
        attrs.update(extra or {})
        return self.cse.create(f"{self.cnt}", TY_SUB, attrs)

    def alarm(self, seq: int, note: str = "") -> tuple[Resp, float]:
        t = time.time()
        r = self.cse.create(f"{self.cnt}", TY_CIN,
                            {"cnf": "application/json",
                             "con": json.dumps({"seq": seq, "t": t, "note": note})})
        return r, t

    def notifs(self, tag: str, mark: int = 0) -> list[dict]:
        return [e for e in self.rx.since(mark) if e["path"].rstrip("/") == f"/{tag}" and not e["verification"]]

    def wait_notifs(self, tag: str, n: int, mark: int, timeout: float) -> list[dict]:
        end = time.time() + timeout
        while time.time() < end:
            got = self.notifs(tag, mark)
            if len(got) >= n:
                return got
            time.sleep(0.1)
        return self.notifs(tag, mark)

    @staticmethod
    def ri_of(ev: dict) -> str | None:
        return (ev.get("resource") or {}).get("ri")

    # ── 測項 ──
    def t0_env(self) -> dict:
        r = self.cse.retrieve("")
        cb = r.res()
        return {"reachable": r.ok, "rsc": r.rsc, "http": r.http, "error": r.error,
                "csi": cb.get("csi"), "ri": cb.get("ri"), "cst": cb.get("cst"),
                "srt": cb.get("srt"), "poa": cb.get("poa"),
                "server_header_hint": "見 result.json 的 request_log"}

    def t1_baseline(self) -> dict:
        tag = "t1"
        mark = self.rx.mark()
        s = self.new_sub("sub-t1", tag)
        vrq = [e for e in self.rx.since(mark) if e["verification"]]
        out = {"create_sub": s.summary(), "verification_request_seen": bool(vrq)}
        if not s.ok:
            return out
        lat, sent = [], []
        for i in range(5):
            m = self.rx.mark()
            r, t = self.alarm(i, "baseline")
            sent.append(r.res().get("ri"))
            got = self.wait_notifs(tag, 1, m, self.wait)
            if got:
                lat.append((got[0]["t"] - t) * 1000)
        delivered = {self.ri_of(e) for e in self.notifs(tag, mark)}
        out.update({"sent": len(sent), "delivered": len([x for x in sent if x in delivered]),
                    "latency_ms": {"p50": _pct(lat, 50), "max": max(lat) if lat else None,
                                   "samples": [round(x, 1) for x in lat]},
                    "sample_notification": (self.notifs(tag, mark) or [{}])[0].get("body")})
        return out

    def t2_failures(self, mode: str) -> dict:
        """接收端用 mode 回應（reset / down / http204 / http500），持續產生告警，觀察訂閱何時被刪。"""
        tag, rn = f"t2-{mode}", f"sub-t2-{mode}"
        self.rx.set_mode("ok")
        s = self.new_sub(rn, tag)
        out: dict = {"mode": mode, "create_sub": s.summary()}
        if not s.ok:
            return out
        mark = self.rx.mark()
        resets0 = self.rx.resets
        self.rx.set_mode(mode)
        n_max = self.limit + 4
        steps, deleted_at, sent = [], None, []
        for i in range(1, n_max + 1):
            r, _ = self.alarm(i, f"failure-{mode}")
            sent.append(r.res().get("ri"))
            time.sleep(self.settle)
            alive = self.cse.exists(f"{self.cnt}/{rn}")
            sub = self.cse.retrieve(f"{self.cnt}/{rn}").res() if alive else {}
            steps.append({"alarm": i, "sub_exists": alive,
                          "nbOfFailedNotifications_visible": sub.get("nfn") or sub.get("nbOfFailedNotifications")})
            if alive is False and deleted_at is None:
                deleted_at = i
                self.log(f"[{mode}] 第 {i} 筆告警後訂閱消失")
                break
        attempts_during = len(self.notifs(tag, mark))
        resets_during = self.rx.resets - resets0
        # 恢復
        self.rx.set_mode("ok")
        m2 = self.rx.mark()
        time.sleep(self.settle)
        r, _ = self.alarm(999, f"after-recover-{mode}")
        new_ri = r.res().get("ri")
        got = self.wait_notifs(tag, 1, m2, self.wait)
        time.sleep(self.settle)
        after = self.notifs(tag, m2)
        resent = [self.ri_of(e) for e in after if self.ri_of(e) in sent]
        out.update({
            "alarms_sent_while_failing": len(sent),
            "deleted_after_n_failures": deleted_at,
            "configured_limit": self.limit,
            "attempts_reaching_receiver_while_failing": attempts_during,
            "connections_reset_while_failing": resets_during if mode == "reset" else None,
            "retries_observed": (max(0, resets_during - len(sent)) if mode == "reset" else
                                 None if mode == "down" else max(0, attempts_during - len(sent))),
            "steps": steps,
            "after_recover": {"new_alarm_delivered": any(self.ri_of(e) == new_ri for e in after) if got else False,
                              "missed_alarms_resent": len(resent)},
        })
        return out

    def t3_short_outage(self) -> dict:
        """失敗次數低於門檻：訂閱存活，但斷線中的告警會不會補送。"""
        tag, rn = "t3", "sub-t3"
        self.rx.set_mode("ok")
        s = self.new_sub(rn, tag)
        out: dict = {"create_sub": s.summary()}
        if not s.ok:
            return out
        n = max(1, self.limit - 1)
        self.rx.set_mode("reset")
        missed = []
        for i in range(n):
            r, _ = self.alarm(i, "short-outage")
            missed.append(r.res().get("ri"))
            time.sleep(self.settle)
        self.rx.set_mode("ok")
        m = self.rx.mark()
        time.sleep(self.wait)                      # 等看看 CSE 會不會自己補送
        spontaneous = len(self.notifs(tag, m))
        r, _ = self.alarm(100, "after-short-outage")
        new_ri = r.res().get("ri")
        self.wait_notifs(tag, 1, m, self.wait)
        time.sleep(self.settle)
        after = self.notifs(tag, m)
        out.update({"alarms_during_outage": n,
                    "sub_alive_after": self.cse.exists(f"{self.cnt}/{rn}"),
                    "spontaneous_notifications_after_recover": spontaneous,
                    "missed_alarms_resent": sum(1 for e in after if self.ri_of(e) in missed),
                    "new_alarm_delivered": any(self.ri_of(e) == new_ri for e in after),
                    "loss_rate": None})
        out["loss_rate"] = round(1 - out["missed_alarms_resent"] / n, 3)
        return out

    def t4_pending(self, pn: int) -> dict:
        tag, rn = f"t4-pn{pn}", f"sub-t4-pn{pn}"
        self.rx.set_mode("ok")
        s = self.new_sub(rn, tag, {"pn": pn})
        out: dict = {"pn": pn, "meaning": {1: "sendLatest", 2: "sendAllPending"}[pn], "create_sub": s.summary()}
        if not s.ok:
            return out
        got_back = self.cse.retrieve(f"{self.cnt}/{rn}").res()
        out["pn_echoed"] = got_back.get("pn")
        n = max(1, min(2, self.limit - 1))        # 不觸發刪除
        self.rx.set_mode("reset")
        missed = []
        for i in range(n):
            r, _ = self.alarm(i, f"pn{pn}")
            missed.append(r.res().get("ri"))
            time.sleep(self.settle)
        self.rx.set_mode("ok")
        m = self.rx.mark()
        time.sleep(self.wait)
        spontaneous = [self.ri_of(e) for e in self.notifs(tag, m)]
        r, _ = self.alarm(100, f"pn{pn}-after")
        self.wait_notifs(tag, 1, m, self.wait)
        time.sleep(self.settle)
        after = [self.ri_of(e) for e in self.notifs(tag, m)]
        expected = 1 if pn == 1 else n
        out.update({"alarms_during_outage": n, "spec_expected_resend": expected,
                    "spontaneous_resend": sum(1 for x in spontaneous if x in missed),
                    "resend_total": sum(1 for x in after if x in missed),
                    "pn_effective": sum(1 for x in after if x in missed) >= expected})
        return out

    def t5_polling_channel(self) -> dict:
        out: dict = {}
        r = self.cse.create(self.ae, TY_PCH, {"rn": "pch"})
        out["create_pch"] = r.summary()
        if not r.ok:
            return out
        out["retrieve_pch"] = self.cse.retrieve(f"{self.ae}/pch").summary()
        # 長輪詢：規格上沒有通知時會掛著等；給短一點的逾時
        out["retrieve_pcu_empty"] = self.cse.retrieve(f"{self.ae}/pch/pcu", timeout=15).summary()
        # 訂閱的 nu 指向 AE 本身（規格：AE 不可達且有 pollingChannel 時，通知進 pollingChannel）
        ae_path = f"{self.cse.base}/{self.ae}"
        s = self.new_sub("sub-t5", "t5", nu=[ae_path])
        out["create_sub_nu_ae"] = s.summary()
        if s.ok:
            self.alarm(1, "polling")
            time.sleep(self.settle)
            out["retrieve_pcu_after_alarm"] = self.cse.retrieve(f"{self.ae}/pch/pcu", timeout=15).summary()
            out["sub_alive_after"] = self.cse.exists(f"{self.cnt}/sub-t5")
        pcu = out["retrieve_pcu_empty"]
        out["long_polling_supported"] = bool(pcu["rsc"] and 2000 <= pcu["rsc"] < 3000) or (
            pcu["error"] is not None and "timed out" in str(pcu["error"]))
        return out

    def t6_discovery(self) -> dict:
        # 用一筆告警的 ct 當基準時間，避免本機與 CSE 時鐘不同步
        r0, _ = self.alarm(-1, "discovery-marker")
        marker_ct = r0.res().get("ct")
        time.sleep(1.1)                                  # ct 精度到秒
        new = [self.alarm(i, "discovery-new")[0].res().get("ri") for i in range(3)]
        total = self.cse.discover(f"{self.cnt}", ty=TY_CIN)
        all_uris = uril(total)
        cra = self.cse.discover(f"{self.cnt}", ty=TY_CIN, cra=marker_ct) if marker_ct else None
        lim = self.cse.discover(f"{self.cnt}", ty=TY_CIN, lim=2)
        cra_uris = uril(cra) if cra else []
        # 取一筆回來看 ri / ct，確認兩階段（先列 URI，再逐筆 RETRIEVE）可行
        sample = self.cse.retrieve(cra_uris[-1] if cra_uris else (all_uris[-1] if all_uris else "")).res()
        return {"marker_ct": marker_ct, "new_after_marker": len(new),
                "discover_all": {"rsc": total.rsc, "count": len(all_uris), "elapsed_ms": round(total.elapsed_ms, 1)},
                "discover_cra": {"rsc": cra.rsc if cra else None, "count": len(cra_uris),
                                 "elapsed_ms": round(cra.elapsed_ms, 1) if cra else None},
                "discover_lim2": {"rsc": lim.rsc, "count": len(uril(lim))},
                "cra_honored": (len(cra_uris) == len(new)) if cra else None,
                "lim_honored": len(uril(lim)) <= 2,
                "sample_retrieve": {k: sample.get(k) for k in ("ri", "rn", "ct", "con")},
                "bytes_discover_all": len(json.dumps(total.body or {}))}

    # ── 執行 ──
    def run(self, only: set[str] | None) -> dict:
        plan = [("T0", "環境", self.t0_env),
                ("T1", "基準通知", self.t1_baseline),
                ("T2-reset", "接收端離線（連線被拒）", lambda: self.t2_failures("reset")),
                ("T2-down", "接收端關閉 socket（觀察封包遲到）", lambda: self.t2_failures("down")),
                ("T2-http204", "接收端回 204", lambda: self.t2_failures("http204")),
                ("T2-http500", "接收端回 500", lambda: self.t2_failures("http500")),
                ("T3", "短暫斷線", self.t3_short_outage),
                ("T4-pn1", "pn=sendLatest", lambda: self.t4_pending(1)),
                ("T4-pn2", "pn=sendAllPending", lambda: self.t4_pending(2)),
                ("T5", "pollingChannel", self.t5_polling_channel),
                ("T6", "Discovery", self.t6_discovery)]
        self.rx.set_mode("ok")
        t0 = self.t0_env()
        self.results["T0"] = t0
        if not t0["reachable"]:
            print(f"連不到 CSE：{t0}")
            return self.results
        self.setup()
        try:
            for key, title, fn in plan[1:]:
                if only and key not in only and key.split("-")[0] not in only:
                    continue
                print(f"▶ {key} {title}", flush=True)
                try:
                    self.use_container(key)
                    self.results[key] = fn()
                except Exception as e:  # 單項失敗不中斷其他測項
                    self.results[key] = {"exception": repr(e), "trace": traceback.format_exc()}
                    self.log(f"{key} 例外：{e!r}")
                self.rx.set_mode("ok")
                self.drop_container()
        finally:
            self.teardown()
        return self.results


def _pct(xs: list[float], p: int) -> float | None:
    if not xs:
        return None
    if len(xs) == 1:
        return round(xs[0], 1)
    return round(statistics.quantiles(xs, n=100, method="inclusive")[p - 1], 1)


def summarize(res: dict, meta: dict) -> str:
    def g(k, *path, default="—"):
        cur = res.get(k)
        for p in path:
            if not isinstance(cur, dict):
                return default
            cur = cur.get(p)
        return default if cur is None else cur

    rows = [
        ("基準：通知送達", "送達", f"{g('T1', 'delivered')}/{g('T1', 'sent')}，p50 {g('T1', 'latency_ms', 'p50')} ms"),
        ("建立訂閱時送驗證請求", "會（vrq）", g("T1", "verification_request_seen")),
    ]
    labels = {"reset": "接收端離線（連線被拒）", "http204": "接收端回 204", "http500": "接收端回 500",
              "down": "接收端關閉 socket（mirrored 網路下封包遲到，僅供觀察）"}
    for m in ("reset", "http204", "http500", "down"):
        k = f"T2-{m}"
        if k not in res:
            continue
        n_del, n_sent = g(k, "deleted_after_n_failures"), g(k, "alarms_sent_while_failing")
        when = (f"門檻設定 {g(k, 'configured_limit')}，第 {n_del} 次連續失敗後刪除" if n_del != "—"
                else f"門檻設定 {g(k, 'configured_limit')}，送了 {n_sent} 筆仍未刪除")
        rows.append((f"{labels[m]}：訂閱何時被刪", "規格未要求刪除", when))
        if m == "down":
            rows.append((f"{labels[m]}：恢復後收到斷線期間的告警", "—",
                         f"{g(k, 'after_recover', 'missed_alarms_resent')} 筆（TCP 重傳遲到，不是 CSE 補送）"))
        else:
            rows.append((f"{labels[m]}：恢復後補送漏掉的", "依 pn / nsp", g(k, "after_recover", "missed_alarms_resent")))
        if m == "reset":
            rows.append((f"{labels[m]}：失敗期間的連線嘗試", "—",
                         f"{g(k, 'connections_reset_while_failing')} 次（{n_sent} 筆告警）"))
    if "T3" in res:
        rows.append(("短暫斷線（連線被拒，未達門檻）漏接率", "—", g("T3", "loss_rate")))
    for pn in (1, 2):
        k = f"T4-pn{pn}"
        if k in res:
            echo = "回應未包含 pn" if g(k, "pn_echoed") == "—" else f"回讀 pn={g(k, 'pn_echoed')}"
            rows.append((f"pn={pn}（{g(k, 'meaning')}）補送", f"補送 {g(k, 'spec_expected_resend')} 筆",
                         f"建立 rsc={g(k, 'create_sub', 'rsc')}，{echo}，實際補送 {g(k, 'resend_total')} 筆"))
    if "T5" in res:
        rows.append(("pollingChannel 建立", "支援", f"rsc={g('T5', 'create_pch', 'rsc')}"))
        rows.append(("pollingChannelURI 長輪詢", "支援",
                     f"rsc={g('T5', 'retrieve_pcu_empty', 'rsc')} {g('T5', 'retrieve_pcu_empty', 'error', default='')}"))
    if "T6" in res:
        rows.append(("Discovery fu=1&ty=4", "支援", f"rsc={g('T6', 'discover_all', 'rsc')}，{g('T6', 'discover_all', 'count')} 筆"))
        rows.append(("Discovery cra 過濾", "支援",
                     f"{'生效' if g('T6', 'cra_honored') is True else '未生效'}（回 {g('T6', 'discover_cra', 'count')} 筆，預期 {g('T6', 'new_after_marker')}）"))
        rows.append(("Discovery lim", "支援", "生效" if g("T6", "lim_honored") is True else "未生效"))

    head = "# OM2M 行為實測結果\n\n"
    if meta.get("mock"):
        head += "> ⚠️ **這是 `--mock` 模擬 CSE 的結果，只用來驗證腳本，不是 OM2M 的實測數據。**\n\n"
    head += (f"- 時間：{meta['time']}\n- CSE：{meta['cse_url']}（{meta['cse_id']}/{meta['cse_name']}）\n"
             f"- OM2M 刪除門檻設定：{meta['limit']}\n- 每步等待：{meta['settle']} 秒\n\n")
    table = "| 項目 | 規格 | 實測 |\n|---|---|---|\n" + "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows)
    return head + table + "\n\n完整紀錄見 `result.json`。\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="OM2M 通知可靠度行為實測")
    ap.add_argument("--env", help=".env 路徑（預設往上層找）")
    ap.add_argument("--mock", action="store_true", help="用內建模擬 CSE 驗證腳本")
    ap.add_argument("--only", help="只跑這些測項，例如 T1,T2,T5")
    ap.add_argument("--keep", action="store_true", help="不刪除測試資源")
    ap.add_argument("--settle", type=float, default=1.5, help="每筆告警後等待秒數（通知是非同步送）")
    ap.add_argument("--wait", type=float, default=5.0, help="等通知到達的逾時秒數")
    ap.add_argument("--out", default=str(HERE / "results"))
    a = ap.parse_args()

    env = load_env(a.env)
    port = int(env.get("RECEIVER_PORT", 9090))
    limit = int(env.get("OM2M_FAILED_NOTIFY_LIMIT", 3))
    outdir = Path(a.out) / (datetime.now().strftime("%Y%m%d-%H%M%S") + ("-mock" if a.mock else ""))
    outdir.mkdir(parents=True, exist_ok=True)

    mock_srv = None
    if a.mock:
        from mock_cse import MockCSE
        mock_srv = MockCSE(port=0, failed_limit=limit)
        mock_srv.start()
        cse = CSE(url=mock_srv.url, cse_id="in-cse", cse_name="in-name", origin="admin:admin")
        rx_host = "127.0.0.1"
        a.settle, a.wait = min(a.settle, 0.4), min(a.wait, 1.5)
    else:
        cse = CSE.from_env(env)
        rx_host = env.get("RECEIVER_PUBLIC_HOST", "127.0.0.1")

    rx = NotificationReceiver(env.get("RECEIVER_BIND", "0.0.0.0"), port, outdir / "notifications.jsonl")
    runner = Runner(cse, rx, f"http://{rx_host}:{port}", limit, a.settle, a.wait, a.keep, a.mock)
    meta = {"time": datetime.now().isoformat(timespec="seconds"), "cse_url": cse.url, "cse_id": cse.cse_id,
            "cse_name": cse.cse_name, "limit": limit, "settle": a.settle, "wait": a.wait, "mock": a.mock,
            "receiver": runner.rx_url, "ae": runner.ae}
    print(f"CSE {cse.url}  接收器 {runner.rx_url}  門檻 {limit}  輸出 {outdir}")
    try:
        res = runner.run(set(a.only.split(",")) if a.only else None)
    finally:
        rx.stop()
        if mock_srv:
            mock_srv.stop()

    (outdir / "result.json").write_text(json.dumps({"meta": meta, "results": res, "request_log": cse.log},
                                                   ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    md = summarize(res, meta)
    (outdir / "summary.md").write_text(md, encoding="utf-8")
    print("\n" + md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
