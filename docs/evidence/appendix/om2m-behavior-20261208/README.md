# OM2M 行為實測證據（2026-12-08，第二輪）

這是**未修改的上游 1.4.1**：`~/om2m/src` 的 Notifier.java 沒有 Lab 5 的兩處修改，連續失敗會刪訂閱。
課堂用的 Lab 5 修改版和專題自己的專案版另外在 2026-12-09 測過，見 [../om2m-behavior-20261209-lab5/](../om2m-behavior-20261209-lab5/README.md) 和 [../om2m-behavior-20261209-project/](../../om2m-behavior-20261209-project/README.md)。主實驗用專案版，這裡留作上游行為的對照。

這裡放的是 [../../om2m-static-findings.md](../../../om2m-static-findings.md) 文末「實測對照表」的佐證。
資料來自 2026-12-08 的第二輪真機實測：用 `tests/om2m_behavior/run_behavior_tests.py` 對真的 OM2M 跑出來，原始輸出在 `tests/om2m_behavior/results/20261208-191912/`，沒有進 git。

## 環境

| 項目 | 值 |
|---|---|
| 日期時間 | 2026-12-08 19:19:12–19:22:16（台灣時間），OM2M 於 19:19:04 啟動 |
| OM2M | 原始碼 tag 1.4.1（沒有 Lab 5 修改），在 `~/om2m/src` 自行建置的 IN-CSE product；Jetty 8.1.16 |
| CSE | `in-cse` / `in-name`，`http://127.0.0.1:18080`（Windows 的 8080 被其他程式佔用，改用 18080） |
| 刪除門檻 | `org.eclipse.om2m.subscriptions.nbOfFailedNotificationsBeforeDeletion=3` |
| 資料庫 | `dbReset=true`，每次啟動清空 |
| Java | OpenJDK 1.8.0_452 |
| Python | 3.8.10（只用標準函式庫） |
| 作業系統 | Windows 11 上的 WSL2 Ubuntu-20.04，`networkingMode=mirrored` |
| 指令 | `python3 tests/om2m_behavior/run_behavior_tests.py --settle 3 --wait 10` |

**mirrored 網路注意事項**：這台連到沒人 listen 的 127.0.0.1 埠不會回 RST，而是卡到逾時，接收器重開後 TCP 重傳才送到。
所以「接收端離線」用接收器的 `reset` 模式（accept 後送 RST）模擬；`down`（關 socket）只當封包遲到的觀察。

## 檔案

| 檔案 | 內容 |
|---|---|
| `summary.md` | 腳本產出的規格與實測對照表 |
| `result.json` | 每個測項的細節（`results`）與每一個 HTTP 請求的方法、URL、回應碼、耗時、回應內容（`request_log`） |
| `notifications.jsonl` | 通知接收器收到的每一則 NOTIFY，一行一則，`t` 是收到的時間（epoch 秒），`path` 對應測項 |
| `om2m-log-excerpt.txt` | OM2M `log.out` 的摘錄：只取 19:19 那次啟動之後、與通知、刪除訂閱、pollingChannel、驗證請求相關的紀錄；每段開頭 `L<行號>` 是 log.out 的原始行號，時間戳保留原樣 |

`om2m-log-excerpt.txt` 裡的 `X-M2M-Origin: admin:admin` 是 OM2M 的預設帳密，只用在本機測試；部署到公網前會改掉。
我檢查過這些檔案，除了上面的預設帳密，沒有其他密碼、金鑰或 token，出現的 IP 只有 127.0.0.1。

## 各測項的訂閱 ID

每個測項有自己的 container（`ALARM-<測項>`）與訂閱，log 裡用訂閱 ID 對應：

| 測項 | 訂閱 ID | notifications.jsonl 的 `path` |
|---|---|---|
| 基準通知 | `/in-cse/sub-511600882` | `/t1` |
| 接收端離線（連線被拒） | `/in-cse/sub-833300213` | `/t2-reset` |
| 接收端關閉 socket（觀察） | `/in-cse/sub-662443364` | `/t2-down` |
| 接收端回 204 | `/in-cse/sub-90141070` | `/t2-http204` |
| 接收端回 500 | `/in-cse/sub-777709106` | `/t2-http500` |
| 短暫斷線 | `/in-cse/sub-273253742` | `/t3` |
| pn=1（sendLatest） | `/in-cse/sub-353309484` | `/t4-pn1` |
| pn=2（sendAllPending） | `/in-cse/sub-50498932` | `/t4-pn2` |

## 結論與證據對照

| 結論 | 證據 |
|---|---|
| 建立訂閱時會先送驗證請求 | `notifications.jsonl` 每個 `path` 的第一則都是 `{"m2m:sgn":{"m2m:vrq":true,"m2m:sud":false}}`（`verification: true`），例如第 8 行（`/t2-reset`） |
| 門檻設 3 時，第 5 次連續失敗刪除訂閱 | `om2m-log-excerpt.txt` 第 92、100、108、116 行 `increase failed notifs(0)`～`(3)`，第 124 行 `Reach the limit of failed notifs --> delete subscription /in-cse/sub-833300213`（連線被拒）；回 204：第 222–254 行（sub-90141070）；回 500：第 293–325 行（sub-777709106）。`result.json` 的 `T2-reset.steps`：第 1–4 筆告警後 `sub_exists: true`，第 5 筆後 `false` |
| 不重送 | `result.json` 的 `T2-reset.connections_reset_while_failing = 5`、`alarms_sent_while_failing = 5`、`retries_observed = 0`：5 筆告警只有 5 次連線嘗試。`notifications.jsonl` 中 `/t2-reset` 只有驗證請求那一則 |
| 恢復後不補送 | `result.json` 的 `T2-reset.after_recover.missed_alarms_resent = 0`；`T3.missed_alarms_resent = 0`、`T3.loss_rate = 1.0`；`T4-pn1`、`T4-pn2` 的 `resend_total = 0` |
| 短暫斷線：訂閱還在，但斷線中的告警遺失 | log 第 364、372 行：sub-273253742 只失敗 2 次、沒被刪；`result.json` 的 `T3.sub_alive_after = true`、`new_alarm_delivered = true`；`notifications.jsonl` 第 31 行是恢復後的新告警（seq 100），斷線中的 seq 0、1 沒有出現 |
| 回 HTTP 204 也算失敗 | log 第 222–254 行：接收端回 204 時 sub-90141070 照樣累積失敗並被刪 |
| pn 被接受但無效 | `result.json` 第 397 行起 `T4-pn1`：`create_sub` 回 `2001`，回應內容沒有 `pn` 欄位，`pn_echoed = null`，`resend_total = 0`；`T4-pn2` 相同 |
| pollingChannel 能建立，但不能長輪詢 | `result.json` 的 `request_log` 第 111 筆：建立 `pch` 回 `2001`，帶 `m2m:pcu`；第 113 筆：`GET …/pch/pcu` 回 HTTP 404、`4004 Resource not found`（`T5.retrieve_pcu_empty`，result.json 第 498 行）。log 第 476–523 行是同一個請求的處理與 `ResourceNotFoundException` |
| 訂閱 nu 指向 AE 時建立失敗 | `result.json` 第 505 行 `T5.create_sub_nu_ae`：`5204 Error during the verification request`；log 第 537–573 行 `Notifier.performVerificationRequest` 拋出的例外 |
| Discovery `cra` 被忽略、`lim` 有效 | `request_log` 第 121 筆 `?fu=1&ty=4` 回 4 筆；第 122 筆 `&cra=20261208T192215` 仍回 4 筆（標記之後新建的只有 3 筆）；第 123 筆 `&lim=2` 回 2 筆。`T6.cra_honored = false`、`lim_honored = true`（result.json 第 531 行附近） |
| 關閉 socket 在 mirrored 網路下只是延遲 | `notifications.jsonl` 中 `/t2-down` 斷線期間產生的告警（`con.seq` 2、3、5、6、7）在接收器重開後才到，`t` 比 `con.t` 晚 3–20 秒，順序打亂；log 第 178 行 sub-662443364 只記到一次失敗，訂閱沒被刪（推測是遲到的送達成功把計數歸零，待確認） |

行號以本資料夾內的檔案為準；`request_log` 的「第 N 筆」從 0 起算。
