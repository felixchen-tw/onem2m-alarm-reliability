"""告警 App 的補回與去重邏輯，用假的 CSE，不需要 OM2M：python3 tests/test_alarm_app.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ae"))
from alarm_app import AlarmApp, gaps  # noqa: E402
from om2m import Resp  # noqa: E402


class FakeCSE:
    cse_id = "mn-cse"

    def __init__(self):
        self.alarms, self.up, self.sub = [], True, False

    def reply(self, body, rsc=2000):
        return Resp(200, rsc, body, 0) if self.up else Resp(0, None, None, 0, "down")

    def cin(self, n):
        return self.reply({"m2m:cin": {"ri": f"/mn-cse/cin-{n}", "rn": f"cin_{n}",
                                       "con": json.dumps({"seq": n, "t_gen": 0})}})

    def discover(self, path, **kw):
        return self.reply({"m2m:uril": [f"/mn-cse/x/cin_{n}" for n in self.alarms]})

    def retrieve(self, path, **kw):
        if path == "acp-sub-app":
            return self.reply({"m2m:acp": {"ri": "acp"}})
        if path.endswith("/la"):
            return self.cin(self.alarms[-1]) if self.alarms else self.reply(None, 4004)
        return self.cin(int(path.rsplit("_", 1)[1]))

    def exists(self, path):
        return self.sub if self.up else None

    def delete(self, path):
        self.sub = False
        return self.reply(None)

    def create(self, *a, **kw):
        self.sub = self.up
        return self.reply(None, 2001)


def notify(app, n):
    app.on_event({"mode": "ok", "verification": False,
                  "resource": {"rn": f"cin_{n}", "con": json.dumps({"seq": n, "t_gen": 0})}})


with tempfile.TemporaryDirectory() as d:
    cse, log = FakeCSE(), Path(d) / "a.jsonl"
    cse.alarms = [1, 2]
    app = AlarmApp("discovery", cse, cse, "http://app/", log)
    app.start()
    assert app.unique == 0, "啟動前的告警不算"

    cse.alarms.append(3); notify(app, 3); app.tick()
    assert (app.unique, app.dups) == (1, 0), "正常時只靠通知"

    cse.up = False; app.tick()
    cse.alarms += [4, 5]; cse.sub = False          # 斷線期間漏兩筆，訂閱也被刪
    cse.up = True; app.tick()
    assert app.unique == 3 and cse.sub, "恢復後補回並重建訂閱"

    notify(app, 5)
    assert (app.unique, app.dups) == (3, 1), "遲到的通知只算重複"

    cse.alarms.append(6); app.tick()
    assert app.unique == 3, "通知可能還在路上，第一次心跳先不補"
    app.tick()
    assert app.unique == 4, "第二次心跳還沒到就補"

    again = AlarmApp("discovery", cse, cse, "http://app/", log)
    again.start()
    assert again.unique == 0, "用同一個 log 重開，不會重收"
    cse.alarms.append(7)
    third = AlarmApp("discovery", cse, cse, "http://app/", log)
    third.start()
    assert third.unique == 1, "App 關著的時候漏掉的，重開會補"
assert gaps({3, 5, 6, 9, 10}) == "#4、#7-#8" and gaps({1, 2}) == "無" and gaps(set()) == "無"
assert gaps(set(), 5, 7) == "#5-#7" and gaps({6}, 5, 8) == "#5、#7-#8", "整段沒收到也要看得出來"
assert gaps(set(), 5, None) == "無" and gaps(set(), 5, 4) == "無", "還沒產生新告警時不算缺"

with tempfile.TemporaryDirectory() as d:   # 直接通知：心跳只記斷線，不補回
    cse, log = FakeCSE(), Path(d) / "d.jsonl"
    app = AlarmApp("direct", cse, cse, "http://app/", log)
    app.start()
    cse.up = False; app.tick()
    cse.alarms += [2, 3]
    cse.up = True; app.tick()
    notify(app, 4)
    assert app.status().endswith("缺 #1-#3"), app.status()
    events = [json.loads(l).get("event") for l in log.read_text().splitlines()]
    assert "disconnected" in events and "reconnected" in events and "recovered" not in events
    assert app.unique == 1
print("通過")
