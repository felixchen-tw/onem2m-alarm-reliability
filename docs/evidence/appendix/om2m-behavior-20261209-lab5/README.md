# OM2M 行為實測證據（2026-12-09，Lab 5 修改版）

這一輪測的是課程 Lab 5 改過的 OM2M，也就是課堂上和 Lab 8 Docker image 用的那一版。
後來發現這一版會把管理者帳密放進每一則通知，主實驗和部署改用只保留「不刪訂閱」的專案版，見 [../om2m-behavior-20261209-project/](../../om2m-behavior-20261209-project/README.md)。這裡留作對照。
前一天測的是沒改過的上游 1.4.1，放在 [../om2m-behavior-20261208/](../om2m-behavior-20261208/README.md)，留著當對照。
兩版結果的比較見 [../../om2m-static-findings.md](../../../om2m-static-findings.md) 文末的實測對照表。

腳本和指令都跟前一天一樣，原始輸出在 `tests/om2m_behavior/results/20261209-094243/`，沒有進 git。

## Lab 5 改了什麼

Lab 5 要求改 `org.eclipse.om2m.core/src/main/java/org/eclipse/om2m/core/notifier/Notifier.java` 兩處，再重新建置。
這台的改動在 `D:\NCKU\om2m\src`（tag 1.4.1，commit `da120910`），行號以改完的檔案為準：

| 行號 | 原本 | 改成 | 目的 |
|---|---|---|---|
| 257–259 | `request.setFrom("/" + Constants.CSE_ID);` | 註解掉，改成 `request.setFrom(Constants.ADMIN_REQUESTING_ENTITY);` | 通知改用管理者身分送，讓 IN-CSE 收下 MN-CSE 轉來的通知（原本回 4103） |
| 316–317 | `deleteSubscription(sub.getResourceID());` | 註解掉 | 通知連續失敗也不刪訂閱 |

`deleteSubscription` 下一行的 `LOGGER.error("Reach the limit ...")` 沒有拿掉，所以 log 照樣印「delete subscription」，但訂閱其實還在。看 log 時要注意這一點。

我用 `javap -c` 檢查過實際跑的 core jar：`Notifier$NotificationWorker$1` 裡沒有呼叫 `Notifier.access$2`（也就是 `deleteSubscription`）；上游原版的 jar 有。

## 環境

| 項目 | 值 |
|---|---|
| 日期時間 | 2026-12-09 09:42:43–09:45:47（台灣時間），OM2M 於 09:42 啟動 |
| OM2M | `D:\NCKU\om2m\src` 在 2026-11-13 建置的 IN-CSE product，複製到 WSL 的 `~/om2m-lab5/in-cse` 執行；core jar 為 `org.eclipse.om2m.core_1.1.0.20261113-0923.jar`（SHA-256 開頭 `6e6affaa7134582f`，和 D 槽原檔相同） |
| 設定 | 只把複本 `config.ini` 的 HTTP 埠從 8080 改成 18080；其他照原樣：`dbReset=false`、`nbOfFailedNotificationsBeforeDeletion=3` |
| 資料庫 | 一起複製過來的 Lab 資料庫（CSEBase 建立於 2026-11-13），沒有清空 |
| CSE | `in-cse` / `in-name`，`http://127.0.0.1:18080` |
| Java | OpenJDK 1.8.0_452 |
| Python | 3.8.10（只用標準函式庫） |
| 作業系統 | Windows 11 上的 WSL2 Ubuntu-20.04，`networkingMode=mirrored` |
| 指令 | `python3 tests/om2m_behavior/run_behavior_tests.py --settle 3 --wait 10` |

mirrored 網路的注意事項和前一天相同：「接收端離線」用接收器的 `reset` 模式模擬，關閉 socket（`down`）只當封包遲到的觀察。

## 檔案

| 檔案 | 內容 |
|---|---|
| `summary.md` | 腳本產出的規格與實測對照表 |
| `result.json` | 每個測項的細節（`results`），以及每一個 HTTP 請求的方法、URL、回應碼、耗時、回應內容（`request_log`） |
| `notifications.jsonl` | 通知接收器收到的每一則 NOTIFY，一行一則，`t` 是收到的時間（epoch 秒），`path` 對應測項 |
| `om2m-log-excerpt.txt` | OM2M `log.out` 的摘錄：只取 09:42 這次啟動之後、跟通知、pollingChannel、Discovery、驗證請求有關的紀錄。每段開頭的 `L<行號>` 是 log.out 的原始行號 |

`X-M2M-Origin: admin:admin` 是 OM2M 的預設帳密，只用在本機測試，部署到公網前會改掉。
這一版的通知本身也帶 `admin:admin`（Lab 5 第一處修改造成的），所以 `notifications.jsonl` 的 headers 裡也看得到。
除此之外沒有其他密碼、金鑰或 token，出現的 IP 只有 127.0.0.1。

## 各測項的訂閱 ID

| 測項 | 訂閱 ID | notifications.jsonl 的 `path` |
|---|---|---|
| 基準通知 | `/in-cse/sub-445986063` | `/t1` |
| 接收端離線（連線被拒） | `/in-cse/sub-393430255` | `/t2-reset` |
| 接收端關閉 socket（觀察） | `/in-cse/sub-953164173` | `/t2-down` |
| 接收端回 204 | `/in-cse/sub-186433591` | `/t2-http204` |
| 接收端回 500 | `/in-cse/sub-569736700` | `/t2-http500` |
| 短暫斷線 | `/in-cse/sub-475359851` | `/t3` |
| pn=1（sendLatest） | `/in-cse/sub-814662954` | `/t4-pn1` |
| pn=2（sendAllPending） | `/in-cse/sub-229516780` | `/t4-pn2` |

## 結論與證據對照

| 結論 | 證據 |
|---|---|
| 連續失敗不再刪訂閱，恢復後新告警收得到 | `result.json` 的 `T2-reset.steps`：7 筆告警後 `sub_exists` 全是 `true`，`deleted_after_n_failures = null`，`after_recover.new_alarm_delivered = true`；`notifications.jsonl` 第 9 行是恢復後的新告警（seq 999）。回 204、回 500 也一樣（第 28、38 行） |
| log 仍印「delete subscription」，但只是訊息 | `om2m-log-excerpt.txt` 第 172–238 行 `increase failed notifs(0)`～`(3)`，第 260、282、304 行連續三次 `Reach the limit of failed notifs --> delete subscription /in-cse/sub-393430255`；同一個訂閱之後照常送通知 |
| 不重送 | `T2-reset.connections_reset_while_failing = 7`、`alarms_sent_while_failing = 7`、`retries_observed = 0`：7 筆告警只有 7 次連線嘗試 |
| 恢復後不補送 | `T2-reset.after_recover.missed_alarms_resent = 0`（result.json 第 174 行）；回 204、回 500 同樣是 0（第 320、393 行）；`T3.missed_alarms_resent = 0`、`loss_rate = 1.0`（第 423、425 行）；`notifications.jsonl` 的 `/t3` 只有恢復後的 seq 100（第 41 行） |
| 回 HTTP 204 仍算失敗 | `om2m-log-excerpt.txt` 第 368–416 行：sub-186433591 照樣累積失敗次數 |
| pn 被接受但無效 | `T4-pn1`、`T4-pn2` 的 `pn_echoed = null`、`resend_total = 0`（result.json 第 453–490 行） |
| pollingChannel 不能長輪詢 | `request_log` 第 134 筆 `GET …/pch/pcu` 回 `4004`；log 摘錄第 724 行 `ResourceNotFoundException` |
| 訂閱 nu 指向 AE 時建立失敗 | `T5.create_sub_nu_ae`：`5204 Error during the verification request`（result.json 第 535 行）；log 摘錄第 750 行起 `Notifier.performVerificationRequest` 的例外 |
| Discovery `cra` 被忽略、`lim` 有效 | `request_log` 第 142 筆 `?fu=1&ty=4` 回 4 筆，第 143 筆加 `cra` 仍回 4 筆，第 144 筆 `lim=2` 回 2 筆；`T6.cra_honored = false`、`lim_honored = true`（第 561–562 行） |
| 通知的 From 變成管理者 | `notifications.jsonl` 裡 40 則一般通知的 `X-M2M-Origin` 都是 `admin:admin`；驗證請求（8 則）仍是 `/in-cse`。前一天的原版全部是 `/in-cse` |

行號以本資料夾內的檔案為準；`request_log` 的「第 N 筆」從 0 起算。
