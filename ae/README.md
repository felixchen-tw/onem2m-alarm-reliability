# ae：各個 AE 程式

| 程式 | AE-ID | 跑在哪 | 做什麼 |
|---|---|---|---|
| `sensors.py` | CPM-F1-01、CPM-F2-01、CTH-F1-01、CTH-F2-01 | Mini PC | 模擬兩層樓的電表和溫溼度計，定時寫入 contentInstance |
| `alarm_rule.py` | CAlarmRule | Mini PC | 收電表資料的通知，超過門檻就寫入 `ALARM` container（附序號與產生時間） |
| `mailbox.py` | CMailbox | VPS | 把 MN-CSE 送來的告警通知轉寫進 App 的 `MAILBOX` container |
| `alarm_app.py` | CAlarmApp | MacBook、Android（Termux） | 用 `--mode` 切換直接通知、輪詢信箱、Discovery 補回；去重並記錄收到時間 |
| `setup_tree.py` | 管理者 | Mini PC | 建立 ACP、AE、container 和電表訂閱，再逐條檢查各身分的權限 |

`om2m.py` 是共用的 oneM2M 客戶端，`receiver.py` 是通知接收器，行為實測也用這兩支。全部只用 Python 標準函式庫。

## 怎麼跑

Mini PC 和 VPS 上的程式寫在 `deploy/` 的 compose 裡，`docker compose up -d` 就會一起啟動。第一次部署時，先開 `alarm-rule` 和 `mailbox`，再跑一次 `setup_tree.py`，最後開 `sensors`。建立電表訂閱時，OM2M 會先送驗證請求，所以告警規則要先開著。

App 在 repo 根目錄的 `.env` 填好 `MN_URL`、`IN_URL`、`APP_HOST`（這台的 Tailscale IP），然後：

```bash
python3 ae/alarm_app.py --mode discovery --log results/app.jsonl
```

Demo 時要在同一台並排兩個 App（例如直接通知和 Discovery 補回），各給不同的 `--name` 和 `--port`（9090～9099），兩邊的訂閱就不會互相蓋掉。畫面每收到一筆會顯示已收幾筆、其中幾筆是補回的、還缺哪些序號。App 結束時會刪掉自己的訂閱。

模擬 App 端斷線時，在 Mini PC 跑 `fault-injection/uplink.sh cut-app 60`，MN-CSE 和 App 之間的封包會被丟掉。輪詢信箱還要加上 `--offline 30:60`（第 30 秒起 60 秒不送請求），因為 App 是向 VPS 拿告警，Mini PC 擋不到那一段。
