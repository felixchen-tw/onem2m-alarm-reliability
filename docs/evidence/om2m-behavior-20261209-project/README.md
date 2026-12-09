# OM2M 行為實測證據（2026-12-09，專案版）

這一輪測的是專題自己編的 OM2M：上游 1.4.1 只套用 [deploy/om2m/no-delete-subscription.patch](../../../deploy/om2m/no-delete-subscription.patch)，也就是「連續失敗不刪訂閱」這一處。**主實驗和部署都用這一版。**

課程 Lab 5 還有另一處修改：把通知的發送者改成管理者帳密。這一版沒有採用，因為那樣每一則通知都會把管理者帳密送到手機上。說明見 [deploy/om2m/README.md](../../../deploy/om2m/README.md)。

附錄有另外兩輪當對照，用來說明為什麼要改 OM2M：

- [appendix/om2m-behavior-20261208/](../appendix/om2m-behavior-20261208/README.md)：沒改過的上游 1.4.1。
- [appendix/om2m-behavior-20261209-lab5/](../appendix/om2m-behavior-20261209-lab5/README.md)：課程 Lab 5 修改版。

規格和專案版的對照見 [../../om2m-static-findings.md](../../om2m-static-findings.md) 文末的實測對照表。腳本和參數跟附錄那兩輪一樣，原始輸出在 `tests/om2m_behavior/results/20261209-150156/`，沒有進 git。

## 環境

| 項目 | 值 |
|---|---|
| 日期時間 | 2026-12-09 15:01:56–15:04:44（台灣時間），OM2M 於 15:01:54 啟動 |
| 原始碼 | `~/om2m-project/src`：從 tag `1.4.1`（commit `da120910`）取出，只套用上面那份 patch |
| 建置 | OpenJDK 1.8.0_452、Maven 3.6.3，`mvn clean install -DskipTests=true`；core jar 為 `org.eclipse.om2m.core_1.1.0.20261209-0650.jar` |
| 設定 | 只把 IN-CSE `config.ini` 的 HTTP 埠從 8080 改成 18080；`dbReset=false`、`nbOfFailedNotificationsBeforeDeletion=3` 照原樣 |
| 資料庫 | 這份產品第一次啟動，資料庫是新的（CSEBase 建立於 2026-12-09 15:01:55） |
| 帳密 | `admin:admin`，**只限本機測試**；部署時要換掉，見 [deploy/om2m/README.md](../../../deploy/om2m/README.md) |
| CSE | `in-cse` / `in-name`，`http://127.0.0.1:18080` |
| Python | 3.8.10（只用標準函式庫） |
| 作業系統 | Windows 11 上的 WSL2 Ubuntu-20.04，`networkingMode=mirrored` |
| 指令 | `python3 tests/om2m_behavior/run_behavior_tests.py --settle 3 --wait 10` |

我用 `javap -c` 檢查過這個 jar：`Notifier$NotificationWorker$1` 沒有呼叫 `Notifier.access$2`（`deleteSubscription`），字串常數換成了 `Reach the limit of failed notifs (` 和 `) --> subscription kept: `。

mirrored 網路的注意事項和另外兩輪相同：「接收端離線」用接收器的 `reset` 模式模擬，關閉 socket（`down`）只當封包遲到的觀察。

## 檔案

| 檔案 | 內容 |
|---|---|
| `summary.md` | 腳本產出的規格與實測對照表 |
| `result.json` | 每個測項的細節（`results`），以及每一個 HTTP 請求的方法、URL、回應碼、耗時、回應內容（`request_log`） |
| `notifications.jsonl` | 通知接收器收到的每一則 NOTIFY，一行一則，`t` 是收到的時間（epoch 秒），`path` 對應測項 |
| `om2m-log-excerpt.txt` | OM2M `log.out` 的摘錄：只取 15:01 啟動之後，跟通知、pollingChannel、Discovery、驗證請求有關的紀錄。每段開頭的 `L<行號>` 是 log.out 的原始行號 |

測試腳本的請求帶 `X-M2M-Origin: admin:admin`，這是 OM2M 的預設帳密，只用在本機。這一版的通知本身不帶管理者帳密。
除此之外沒有其他密碼、金鑰或 token，出現的 IP 只有 127.0.0.1。

## 各測項的訂閱 ID

| 測項 | 訂閱 ID | notifications.jsonl 的 `path` |
|---|---|---|
| 基準通知 | `/in-cse/sub-373825795` | `/t1` |
| 接收端離線（連線被拒） | `/in-cse/sub-891845473` | `/t2-reset` |
| 接收端關閉 socket（觀察） | `/in-cse/sub-842202023` | `/t2-down` |
| 接收端回 204 | `/in-cse/sub-689514930` | `/t2-http204` |
| 接收端回 500 | `/in-cse/sub-674161924` | `/t2-http500` |
| 短暫斷線 | `/in-cse/sub-804311957` | `/t3` |
| pn=1（sendLatest） | `/in-cse/sub-661098372` | `/t4-pn1` |
| pn=2（sendAllPending） | `/in-cse/sub-706348687` | `/t4-pn2` |

## 結論與證據對照

| 結論 | 證據 |
|---|---|
| 通知的發送者是 `/in-cse`，不帶管理者帳密 | `notifications.jsonl` 全部 48 則（8 則驗證請求、40 則一般通知）的 `X-M2M-Origin` 都是 `/in-cse` |
| 連續失敗不刪訂閱，恢復後新告警收得到 | `result.json` 的 `T2-reset.steps`：7 筆告警後 `sub_exists` 全是 `true`，`deleted_after_n_failures = null`，`after_recover.new_alarm_delivered = true`；`notifications.jsonl` 第 9 行是恢復後的新告警（seq 999）。回 204、回 500 也一樣（第 28、38 行） |
| log 如實寫「保留訂閱」 | `om2m-log-excerpt.txt` 第 59–125 行 `increase failed notifs(0)`～`(3)`，第 147、169、191 行 `Reach the limit of failed notifs (4) --> subscription kept: /in-cse/sub-891845473`；回 204 是第 255–303 行，回 500 是第 323–371 行 |
| 不重送 | `T2-reset.connections_reset_while_failing = 7`、`alarms_sent_while_failing = 7`、`retries_observed = 0`：7 筆告警只有 7 次連線嘗試 |
| 恢復後不補送 | `T2-reset.after_recover.missed_alarms_resent = 0`（result.json 第 174 行）；回 204、回 500 也是 0（第 320、393 行）；`T3.missed_alarms_resent = 0`、`loss_rate = 1.0`（第 423、425 行）；`notifications.jsonl` 的 `/t3` 只有恢復後的 seq 100（第 41 行） |
| 回 HTTP 204 仍算失敗 | log 摘錄第 255–303 行：sub-689514930 照樣累積失敗次數 |
| pn 被接受但無效 | `T4-pn1`、`T4-pn2` 的 `pn_echoed = null`、`resend_total = 0`（result.json 第 453–490 行） |
| pollingChannel 不能長輪詢 | `request_log` 第 134 筆 `GET …/pch/pcu` 回 `4004`；log 摘錄第 611 行 `ResourceNotFoundException` |
| 訂閱 nu 指向 AE 時建立失敗 | `T5.create_sub_nu_ae`：`5204`（result.json 第 535 行）；log 摘錄第 637 行起 `Notifier.performVerificationRequest` 的例外 |
| Discovery `cra` 被忽略、`lim` 有效 | `request_log` 第 142 筆 `?fu=1&ty=4` 回 4 筆，第 143 筆加 `cra` 仍回 4 筆，第 144 筆 `lim=2` 回 2 筆；`T6.cra_honored = false`、`lim_honored = true`（第 561–562 行） |

行號以本資料夾內的檔案為準；`request_log` 的「第 N 筆」從 0 起算。
