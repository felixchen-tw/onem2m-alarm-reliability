"""實驗執行器的指標計算，用假資料，不需要 OM2M：python3 tests/test_run_matrix.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
from run_matrix import runs, summarize  # noqa: E402

assert len(list(runs(1))) == 21 and len(list(runs(5))) == 105

with tempfile.TemporaryDirectory() as d:
    log = Path(d) / "a.jsonl"
    # 序號 11～15；12、13 在斷線中（t_gen 100～160），13 漏掉，14 收到兩次
    recs = [{"event": "baseline"},
            {"seq": 11, "t_gen": 90, "t": 90.1, "dup": False},
            {"seq": 12, "t_gen": 110, "t": 165.0, "dup": False},
            {"seq": 14, "t_gen": 170, "t": 170.2, "dup": False},
            {"seq": 14, "t_gen": 170, "t": 171.0, "dup": True},
            {"seq": 15, "t_gen": 175, "t": 175.3, "dup": False}]
    log.write_text("\n".join(map(json.dumps, recs)))
    fault = [{"t": 100, "event": "cut"}, {"t": 160, "event": "restore"}]
    row = summarize("x", 1, "direct", "uplink", 60, 10, 15, log, fault, 0)
    assert (row["generated"], row["received"], row["missing"], row["dup"]) == (5, 4, 1, 1), row
    assert row["recovery_s"] == "", "有漏就算不出補齊時間"
    assert row["lat_p50_ms"] == 200, row
    recs.insert(2, {"seq": 13, "t_gen": 120, "t": 163.0, "dup": False})
    log.write_text("\n".join(map(json.dumps, recs)))
    row = summarize("x", 1, "discovery", "uplink", 60, 10, 15, log, fault, 0)
    assert row["missing"] == 0 and row["recovery_s"] == 5.0, row
    assert row["out_req"] == "" and row["app_s"] == "", "沒有流量紀錄就留空"
    recs.append({"event": "traffic", "out": 40, "out_bytes": 9000, "notify": 5, "notify_bytes": 3000})
    log.write_text("\n".join(map(json.dumps, recs)))
    row = summarize("x", 1, "discovery", "uplink", 60, 10, 15, log, fault, 0)
    assert (row["app_s"], row["out_req"], row["notify_bytes"]) == (200, 40, 3000), row
print("通過")
