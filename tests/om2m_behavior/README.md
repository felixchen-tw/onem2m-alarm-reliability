# OM2M 行為實測

這組測試回答專題的第一個問題：通知送不到時，OM2M 實際會怎麼做。結果已經用來決定要比較哪些做法。
跑之前可以先看 [../../docs/om2m-static-findings.md](../../docs/om2m-static-findings.md)，那是讀 OM2M 1.4.1 程式碼得到的預期。

## 檔案

| 檔案 | 用途 |
|---|---|
| `limits_check.py` | 單獨實測 container 的 mbs、mia 和訂閱的 exc 有沒有作用，要用管理者身分在 Mini PC 上跑 |
| `run_behavior_tests.py` | 主程式，依序跑 T0–T6，輸出 `results/<時間>/` |
| `../../ae/receiver.py` | 通知接收器，可以切換成 `ok`、`http204`、`http500`、`reset`、`down`、`blackhole`，也能單獨執行。模擬斷線請用 `reset`（收到連線就回 RST）；`down`（直接關掉 socket）在 WSL mirrored 網路下連線不會馬上被拒，只能用來觀察封包遲到 |
| `../../ae/om2m.py` | 極簡 oneM2M HTTP 客戶端（只用標準函式庫，跟 AE 共用） |
| `mock_cse.py` | 模擬 CSE，只用來確認腳本能跑，**結果不能當數據** |

## 測項

| 代碼 | 測什麼 | 怎麼測 |
|---|---|---|
| T0 | CSE 可達 | RETRIEVE CSEBase |
| T1 | 正常通知 | 建訂閱、送 5 筆告警，量送達數與延遲；順便看建立訂閱時有沒有驗證請求 |
| T2 | 連續失敗 | 接收端分別 `reset`（連線被拒）、回 `204`、回 `500`，另跑一次 `down` 觀察；每個測項用自己的 container，一筆筆送告警，每筆後檢查訂閱是否還在；恢復後看漏掉的有沒有補送、新告警收不收得到 |
| T3 | 短暫斷線 | 失敗次數控制在門檻以下，確認訂閱存活，但斷線中的告警是否就此消失 |
| T4 | `pn` 補送 | 訂閱設 `pn=1`（sendLatest）與 `pn=2`（sendAllPending），斷線後恢復，看有沒有補送 |
| T5 | pollingChannel | 建 `ty=15`、RETRIEVE `pcu`（長輪詢）、訂閱 nu 指向 AE 後送告警再讀 `pcu` |
| T6 | Discovery | `fu=1&ty=4` 列出告警；`cra`、`lim` 有沒有生效；取一筆確認兩階段取回可行 |

## 在 WSL 上跑

1. 啟動 OM2M IN-CSE（Lab 環境，或官方 1.4.1 發行包的 `in-cse/start.sh`）。
2. 設定 `.env`（從專案根目錄的 `.env.example` 複製）：
   - OM2M 和腳本都在 WSL 裡：`CSE_URL=http://127.0.0.1:8080`、`RECEIVER_PUBLIC_HOST=127.0.0.1`
   - OM2M 跑在 Windows、腳本在 WSL：`CSE_URL` 填 Windows 主機 IP（WSL 裡 `ip route | awk '/default/ {print $3}'`），
     `RECEIVER_PUBLIC_HOST` 填 WSL 的 IP（`hostname -I`），並確認 Windows 防火牆允許
   - `OM2M_FAILED_NOTIFY_LIMIT` 填 OM2M `configuration/config.ini` 裡
     `org.eclipse.om2m.subscriptions.nbOfFailedNotificationsBeforeDeletion` 的值（沒有這行就是 5）
3. 執行：

```bash
python3 tests/om2m_behavior/run_behavior_tests.py
# 只跑部分：--only T2,T4    保留資源到網頁介面看：--keep
# 網路比較慢時加長等待：--settle 3 --wait 10
```

4. 到 OM2M 目錄下的 `log.out` 找這些日誌（可截圖放報告）：
   `unable to notify, increase failed notifs`、`Reach the limit of failed notifs --> delete subscription`

## 輸出

`results/<時間>/`（不進 git，整理後的結論寫到 `docs/`）：

- `summary.md`：規格與實測的對照表，可以直接貼進報告
- `result.json`：每個測項的細節與所有 HTTP 請求紀錄（含 rsc、耗時）
- `notifications.jsonl`：接收器收到的每一則通知

## 單獨使用接收器

```bash
python3 ae/receiver.py --port 9090            # 正常回 200
python3 ae/receiver.py --port 9090 --mode http500
```
