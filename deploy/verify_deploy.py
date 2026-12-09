"""部署後的安全與通知檢查（只用標準函式庫）。

1. 預設帳密 admin:admin、guest:guest 打 IN-CSE、MN-CSE 都要被拒絕，新帳密要能用
2. MN-CSE 有註冊到 IN-CSE
3. IN-CSE 上掛 acor=/mn-cse、acop=16 的 ACP 之後，MN-CSE 的通知送得到 IN 上的 AE；沒掛的對照組送不到
4. 記下收件端看到的 X-M2M-Origin，確認不是管理者帳密

用法（在能被 IN-CSE 連到的機器上跑，接收器開在這台）：
  OM2M_CSE_ADMIN=cseadmin:... python3 deploy/verify_deploy.py \
      --in-url http://127.0.0.1:8080 --mn-url http://127.0.0.1:8282 --receiver-host <IN-CSE 連得到的本機位址>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "om2m_behavior"))
from om2m import CSE, TY_ACP, TY_AE, TY_CIN, TY_CNT, TY_SUB  # noqa: E402
from receiver import NotificationReceiver  # noqa: E402

results: list[dict] = []


def check(name: str, ok: bool, detail) -> bool:
    results.append({"check": name, "ok": ok, "detail": detail})
    print(f"[{'OK ' if ok else 'NG '}] {name}: {detail}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-url", default="http://127.0.0.1:8080")
    ap.add_argument("--mn-url", default="http://127.0.0.1:8282")
    ap.add_argument("--in-url-from-mn", required=True, help="MN-CSE 連 IN-CSE 用的網址，例如 http://10.8.0.1:8080")
    ap.add_argument("--receiver-host", required=True, help="IN-CSE 連回接收器用的位址")
    ap.add_argument("--receiver-port", type=int, default=9090)
    ap.add_argument("--out", help="結果寫成 JSON（不含帳密）")
    a = ap.parse_args()
    admin = os.environ.get("OM2M_CSE_ADMIN", "")
    if not admin or admin == "admin:admin":
        sys.exit("請用環境變數 OM2M_CSE_ADMIN 給新的管理者帳密")

    inc = CSE(url=a.in_url, cse_id="in-cse", cse_name="in-name", origin=admin)
    mnc = CSE(url=a.mn_url, cse_id="mn-cse", cse_name="mn-name", origin=admin)

    # 1. 預設帳密被拒、新帳密可用
    for c in (inc, mnc):
        for cred in ("admin:admin", "guest:guest"):
            r = c.retrieve("", origin=cred)
            check(f"{c.cse_id} 拒絕 {cred}", not r.ok, f"http={r.http} rsc={r.rsc}")
        r = c.retrieve("")
        check(f"{c.cse_id} 新管理者帳密可用", r.ok, f"http={r.http} rsc={r.rsc}")

    # 2. MN 已註冊
    r = inc.retrieve("mn-name")
    check("MN-CSE 已註冊到 IN-CSE", r.ok, f"rsc={r.rsc}")

    rcv = NotificationReceiver(port=a.receiver_port)
    rcv.start()
    poa = f"http://{a.receiver_host}:{a.receiver_port}/"
    tag = time.strftime("%H%M%S")
    created: list[tuple[CSE, str]] = []

    try:
        # 3. IN 上建 ACP（只放行 /mn-cse 的 NOTIFY）與兩個收件 AE：有掛 ACP、沒掛 ACP
        cse_acpi = inc.retrieve("").res().get("acpi", [])
        r = inc.create("", TY_ACP, {"rn": f"acp-mn-notify-{tag}",
                                     "pv": {"acr": [{"acor": ["/mn-cse"], "acop": 16}]},
                                     "pvs": {"acr": [{"acor": [admin], "acop": 63}]}})
        check("IN 建立 ACP（/mn-cse, acop 16）", r.ok, f"rsc={r.rsc}")
        acp_ri = r.res().get("ri")
        created.append((inc, f"acp-mn-notify-{tag}"))
        for rn, acpi in ((f"AE-AlarmApp-{tag}", cse_acpi + [acp_ri]), (f"AE-NoACP-{tag}", cse_acpi)):
            r = inc.create("", TY_AE, {"rn": rn, "api": "app-verify", "rr": True, "poa": [poa], "acpi": acpi})
            check(f"IN 建立 {rn}", r.ok, f"rsc={r.rsc}")
            created.append((inc, rn))

        # MN 上的告警來源
        r = mnc.create("", TY_AE, {"rn": f"AE-AlarmRule-{tag}", "api": "rule-verify", "rr": False})
        created.append((mnc, f"AE-AlarmRule-{tag}"))
        alarm = f"AE-AlarmRule-{tag}/ALARM"
        r = mnc.create(f"AE-AlarmRule-{tag}", TY_CNT, {"rn": "ALARM"})
        check("MN 建立 ALARM container", r.ok, f"rsc={r.rsc}")

        def origins_since(mark: int) -> list[str]:
            got = {v for e in rcv.since(mark) for k, v in e["headers"].items() if k.lower() == "x-m2m-origin"}
            return sorted("<管理者帳密>" if v == admin else v for v in got)

        def nu(rn: str, url_form: bool) -> str:
            # url_form：nu 寫成 http 網址，OM2M 直接送、發送者是 /mn-cse；否則寫資源路徑，經 Router 轉送
            return f"{a.in_url_from_mn}/~/in-cse/in-name/{rn}" if url_form else f"/in-cse/in-name/{rn}"

        # 對照組：沒掛 ACP 的 AE。IN 回 4103 時 OM2M 照樣建立訂閱（只有連不到才算驗證失敗），
        # 所以看的是通知有沒有送到接收器
        mark = rcv.mark()
        r = mnc.create(alarm, TY_SUB, {"rn": "sub-noacp", "nu": [nu(f"AE-NoACP-{tag}", True)], "nct": 1,
                                       "enc": {"net": [3]}})
        mnc.create(alarm, TY_CIN, {"con": json.dumps({"seq": 0, "t_gen": time.time()})})
        time.sleep(5)
        n = len(rcv.since(mark))
        check("對照組：沒掛 ACP 時通知被 IN 擋下", n == 0, f"訂閱 rsc={r.rsc}，接收器收到 {n} 則")
        mnc.delete(f"{alarm}/sub-noacp")

        mark = rcv.mark()
        r = mnc.create(alarm, TY_SUB, {"rn": "sub-app", "nu": [nu(f"AE-AlarmApp-{tag}", True)], "nct": 1,
                                       "enc": {"net": [3]}})
        check("掛 ACP 後訂閱建立成功（驗證請求送到）", r.ok, f"http={r.http} rsc={r.rsc}")
        mnc.create(alarm, TY_CIN, {"con": json.dumps({"seq": 1, "t_gen": time.time()})})
        evs = rcv.wait_for(lambda e: not e["verification"], timeout=10, since=mark)
        check("告警通知送達 IN 上的 AE", bool(evs), f"{len(evs)} 則")
        o = origins_since(mark)
        check("通知不帶管理者帳密", bool(o) and "<管理者帳密>" not in o and "admin:admin" not in o, f"X-M2M-Origin={o}")
        mnc.delete(f"{alarm}/sub-app")

        # 已知問題：nu 寫資源路徑時，OM2M 的 Notifier.notify() 把發送者換成管理者帳密，ACP 形同虛設
        mark = rcv.mark()
        r = mnc.create(alarm, TY_SUB, {"rn": "sub-path", "nu": [nu(f"AE-NoACP-{tag}", False)], "nct": 1,
                                       "enc": {"net": [3]}})
        results.append({"check": "紀錄：nu 寫資源路徑", "ok": True,
                        "detail": f"沒掛 ACP 也建立 rsc={r.rsc}；X-M2M-Origin={origins_since(mark)}"})
        print(f"[紀錄] nu 寫資源路徑：沒掛 ACP 也建立 rsc={r.rsc}；X-M2M-Origin={origins_since(mark)}")
    finally:
        for c, path in reversed(created):
            c.delete(path)
        rcv.stop()

    if a.out:
        Path(a.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [x["check"] for x in results if not x["ok"]]
    print("全部通過" if not failed else f"未通過：{failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
