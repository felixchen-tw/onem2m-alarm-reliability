"""在 MN-CSE、IN-CSE 上建立 ACP、各 AE、container 與固定訂閱，可以重複執行。

每個 AE 用自己的 AE-ID 註冊，權限由各自的 ACP 給；管理者帳密只有這支腳本用，AE 程式都不碰。
要在告警規則 AE 開著的時候跑，因為 OM2M 建立訂閱時會先送驗證請求。

  OM2M_CSE_ADMIN=... MN_URL=... IN_URL=... python3 ae/setup_tree.py          # 建立，接著檢查權限
  OM2M_CSE_ADMIN=... MN_URL=... IN_URL=... python3 ae/setup_tree.py --check  # 只檢查權限
"""
from __future__ import annotations

import json
import os
import sys

from om2m import CSE, TY_ACP, TY_AE, TY_CIN, TY_CNT, TY_SUB

C, R, U, D, N, DISC = 1, 2, 4, 8, 16, 32
SENSORS = {"AE-PowerMeter-F1-01": "CPM-F1-01", "AE-PowerMeter-F2-01": "CPM-F2-01",
           "AE-THSensor-F1-01": "CTH-F1-01", "AE-THSensor-F2-01": "CTH-F2-01"}
METERS = [rn for rn in SENSORS if "PowerMeter" in rn]


def ensure(cse: CSE, parent: str, ty: int, attrs: dict, origin: str | None = None) -> str:
    """建立資源並回傳 resourceID；已經存在就沿用，ACP 和 container 則更新成目前的設定。"""
    path = f"{parent}/{attrs['rn']}" if parent else attrs["rn"]
    r = cse.create(parent, ty, attrs, origin=origin)
    if r.rsc == 4105 and ty in (TY_ACP, TY_CNT):
        r = cse.update(path, ty, {k: v for k, v in attrs.items() if k != "rn"})
    if not r.ok and r.rsc != 4105:
        sys.exit(f"建立 {cse.cse_id}/{path} 失敗：http={r.http} rsc={r.rsc} {r.body or r.error}")
    print(f"{'沿用' if r.rsc == 4105 else '完成'} {cse.cse_id}/{path}")
    return cse.retrieve(path).res()["ri"]


def limits(mni: int, days: int) -> dict:
    # OM2M 1.4.1 只執行 mni，mbs、mia 存下來但沒有作用（tests/om2m_behavior/limits_check.py），照規格還是設上
    return {"mni": mni, "mbs": 1_000_000, "mia": days * 86400}


def acp(cse: CSE, rn: str, rules: dict[str, int], self_rules: dict[str, int] | None = None) -> str:
    def acr(d): return {"acr": [{"acor": [o], "acop": op} for o, op in d.items()]}
    return ensure(cse, "", TY_ACP, {"rn": rn, "pv": acr(rules),
                                    "pvs": acr({cse.origin: 63, **(self_rules or {})})})


def build(mn: CSE, inc: CSE, rule_url: str, mailbox_url: str) -> None:
    # ── MN-CSE ──
    admin = mn.retrieve("").res()["acpi"]
    viewer = acp(mn, "acp-viewer", {"CViewer": R | DISC})
    for rn, aei in SENSORS.items():
        ids = admin + [viewer, acp(mn, f"acp-sensor-{aei[1:]}", {aei: C | R})]
        ensure(mn, "", TY_AE, {"rn": rn, "api": "sensor", "rr": False, "acpi": ids}, origin=aei)
        ensure(mn, rn, TY_CNT, {"rn": "DATA", **limits(1440, 2), "acpi": ids})
        if rn in METERS:
            ensure(mn, rn, TY_CNT, {"rn": "ENERGY", **limits(1000, 30), "acpi": ids})
    rule = acp(mn, "acp-rule", {"CAlarmRule": R | N})
    ensure(mn, "", TY_AE, {"rn": "AE-AlarmRule", "api": "alarm-rule", "rr": True, "acpi": admin + [rule, viewer]},
           origin="CAlarmRule")
    # App 要在重連時重建自己的訂閱，所以在 ALARM 上需要 C；OM2M 分不出「建訂閱」和「寫資料」的 C
    alarm = acp(mn, "acp-alarm", {"CAlarmRule": C | R, "CAlarmApp": C | R | N | DISC})
    ensure(mn, "AE-AlarmRule", TY_CNT, {"rn": "ALARM", **limits(1000, 30),
                                       "acpi": admin + [alarm, viewer]})
    # 只掛在 App 的訂閱上；self 權限讓 App 讀得到這個 ACP 的 resourceID
    acp(mn, "acp-sub-app", {"CAlarmApp": R | U | D}, {"CAlarmApp": R})
    for rn in METERS:
        ensure(mn, f"{rn}/DATA", TY_SUB, {"rn": "sub-rule", "nu": [f"{rule_url}/{rn}"], "nct": 1,
                                          "enc": {"net": [3]}, "acpi": admin})

    # ── IN-CSE ──
    admin = inc.retrieve("").res()["acpi"]
    notify = acp(inc, "acp-mn-notify", {"/mn-cse": N})
    mailbox = acp(inc, "acp-mailbox", {"CMailbox": C, "CAlarmApp": R | DISC})
    app = acp(inc, "acp-app", {"CAlarmApp": R})
    ensure(inc, "", TY_AE, {"rn": "AE-Mailbox", "api": "mailbox", "rr": True, "poa": [mailbox_url],
                            "acpi": admin + [notify]}, origin="CMailbox")
    ensure(inc, "", TY_AE, {"rn": "AE-AlarmApp", "api": "alarm-app", "rr": False, "acpi": admin + [app]},
           origin="CAlarmApp")
    ensure(inc, "AE-AlarmApp", TY_CNT, {"rn": "MAILBOX", **limits(1000, 30), "acpi": admin + [mailbox]})


def check(mn: CSE, inc: CSE) -> bool:
    """每個身分該做得到的做得到、不該做的回 4103。寫入測試只做「應該被拒」的，不會留下資料。"""
    alarm, data = "AE-AlarmRule/ALARM", "AE-PowerMeter-F1-01/DATA"
    cin = {"con": json.dumps({"note": "acp-check"})}
    ok = True
    for who, what, want, r in [
        ("CPM-F1-01", "讀自己的 DATA", True, mn.retrieve(data, origin="CPM-F1-01")),
        ("CPM-F2-01", "讀別人的 DATA", False, mn.retrieve(data, origin="CPM-F2-01")),
        ("CPM-F2-01", "寫別人的 DATA", False, mn.create(data, TY_CIN, cin, origin="CPM-F2-01")),
        ("CPM-F1-01", "寫 ALARM", False, mn.create(alarm, TY_CIN, cin, origin="CPM-F1-01")),
        ("CAlarmRule", "讀 ALARM", True, mn.retrieve(alarm, origin="CAlarmRule")),
        ("CAlarmRule", "寫 DATA", False, mn.create(data, TY_CIN, cin, origin="CAlarmRule")),
        ("CAlarmApp", "Discovery ALARM", True, mn.discover(alarm, ty=4, origin="CAlarmApp")),
        ("CAlarmApp", "刪 ALARM", False, mn.delete(alarm, origin="CAlarmApp")),
        ("CAlarmApp", "讀電表 DATA", False, mn.retrieve(data, origin="CAlarmApp")),
        ("CViewer", "讀 ALARM", True, mn.retrieve(alarm, origin="CViewer")),
        ("CViewer", "寫 ALARM", False, mn.create(alarm, TY_CIN, cin, origin="CViewer")),
        ("CNobody", "讀 ALARM", False, mn.retrieve(alarm, origin="CNobody")),
        ("CAlarmApp", "讀 MAILBOX", True, inc.retrieve("AE-AlarmApp/MAILBOX", origin="CAlarmApp")),
        ("CAlarmApp", "寫 MAILBOX", False, inc.create("AE-AlarmApp/MAILBOX", TY_CIN, cin, origin="CAlarmApp")),
        ("CNobody", "讀 MAILBOX", False, inc.retrieve("AE-AlarmApp/MAILBOX", origin="CNobody")),
    ]:
        good = r.ok if want else r.rsc == 4103   # 連不上或其他錯誤都不算「被拒」
        ok &= good
        print(f"[{'OK' if good else 'NG'}] {who} {what}：預期{'允許' if want else '拒絕'}，rsc={r.rsc}")
    return ok


if __name__ == "__main__":
    admin = os.environ["OM2M_CSE_ADMIN"]
    mn = CSE(os.environ["MN_URL"], "mn-cse", "mn-name", admin)
    inc = CSE(os.environ["IN_URL"], "in-cse", "in-name", admin)
    if "--check" not in sys.argv:
        build(mn, inc, os.environ.get("RULE_URL", "http://alarm-rule:9000"),
              os.environ.get("MAILBOX_URL", "http://mailbox:9000/"))
    sys.exit(0 if check(mn, inc) else 1)
