# OM2M 1.4.1 靜態檢查與實測結果

來源：Eclipse OM2M 1.4.1 官方發行包 `eclipse-om2m-v1-4-1.zip`（download.eclipse.org/om2m/releases/1.4.1），
用 `javap -c` 反組譯 `org.eclipse.om2m.core`、`commons`、`binding.http` 三個 bundle 的 class 檔閱讀。
第 1–6 節是讀程式碼得到的推論，對象是沒改過的上游 1.4.1。
實測做了三版：2026-12-08 測上游原版，2026-12-09 測課程 Lab 5 修改版和專案版，結果見文末「實測對照表」。
**主實驗和部署用專案版**：上游 1.4.1 只套用「連續失敗不刪訂閱」一處（[deploy/om2m/](../deploy/om2m/README.md)）。
Lab 5 修改版還把通知的發送者改成管理者帳密，會讓每一則通知都帶著管理者帳密，所以不採用；IN-CSE 和 MN-CSE 之間的通知改用 ACP 放行 `/mn-cse`。

## 1. 通知送不到時：不重送、不暫存，連續失敗後刪訂閱

`core.notifier.Notifier$NotificationWorker`：

- 每個 notificationURI 各丟一個執行緒送一次 NOTIFY（`CoreExecutor.postThread`），**沒有重送迴圈**。
- 回應碼等於 `2000 OK` 才算成功，成功時把 subscription 的 `nbOfFailedNotifications` 歸零。
- 其他情況（連不上會被轉成 `5103 TARGET_NOT_REACHABLE`）就把計數加 1，超過門檻就**刪除整個 subscription**，日誌字串是
  `Reach the limit of failed notifs --> delete subscription`。
- 門檻來自系統屬性 `org.eclipse.om2m.subscriptions.nbOfFailedNotificationsBeforeDeletion`，
  程式預設 `5`；發行版 IN-CSE 的 `config.ini` 設成 `3`，MN-CSE 沒設（用預設 5）。
- 失敗的那則通知內容沒有被存下來。

**對專題的意義**：告警送不到就直接消失；斷線期間只要累積幾筆告警，訂閱本身也會被刪掉，恢復後連新的告警都收不到。
這是「直接通知」做法在長時間斷線後永久失聯的原因，也是 Discovery 補回做法必須「重連時檢查並重建訂閱」的依據。
實測結果：上游原版在門檻設 3 時，第 5 次連續失敗刪除（見文末對照表）。
Lab 5 修改版和專案版都把 `deleteSubscription` 註解掉，訂閱不會被刪，恢復後新告警收得到；但斷線期間的告警一樣遺失。
所以主實驗裡「直接通知」的問題是斷線中的告警消失，不是永久失聯。重建訂閱的檢查仍然保留，因為部署到上游版本時還是會被刪。

## 2. 成功的定義很窄：接收端要回 HTTP 200 或 `X-M2M-RSC: 2000`

`binding.http.RestHttpClient` 先讀回應的 `X-M2M-RSC` 標頭，沒有才用 HTTP 狀態碼對應。
而 Notifier 只認 `2000 OK`。所以接收端如果回 `204 No Content` 這類「HTTP 上算成功」的狀態碼，
OM2M 可能也會把它算成失敗並累積計數。實測腳本的接收器有 `http204` 模式專門驗證這點。

## 3. `pendingNotification`（pn）：會存，但沒有任何地方用到

- `commons.resource.Subscription` 和 `SubscriptionEntity` 都有 `pendingNotification`、`notificationStoragePriority`、`latestNotify` 欄位，
  `SubscriptionController` 會把它們寫進資料庫。
- 但 `Notifier`（以及它的內部類別）完全沒有讀這三個欄位。

**預期**：建立帶 `pn` 的 subscription 會成功（`2001`），RETRIEVE 也看得到 `pn`，但斷線恢復後**不會補送**。
也就是「CSE 補送」這個做法在 OM2M 上很可能不成立，屬於「規格有、實作沒做」的落差。

## 4. `<pollingChannel>`：資源建得起來，但不能長輪詢

- `PollingChannelController.doCreate` 有完整實作，建立後子資源名稱是 `pcu`（pollingChannelURI）。
- `PollingChannelUriController`：
  - `doRetrieve` 直接丟 `NotImplementedException("Retrieve operation on PollingChannelURI is not implemented")`，預期回 `5001`。
  - CREATE、UPDATE、DELETE 都是 `OperationNotAllowed`。
- 沒有看到 NOTIFY 被存進 pollingChannel 的路徑。

**預期**：App 無法透過 OM2M 的 pollingChannel 取回通知，「輪詢通道」做法要改成備案：
在 IN-CSE 上放一個 App 專屬的 container 當信箱（MN 的訂閱通知轉寫進去），App 長輪詢或定期 RETRIEVE 它；
或改用 MQTT 持久連線。

## 5. Discovery：HTTP 綁定不解析 `cra`（createdAfter）

`RestHttpServlet` 只把這些 query 參數轉進 FilterCriteria：`fu`、`ty`、`lbl`、`lim`、`lvl`、`ofst`（另有 `rcn`、`drt` 等非過濾參數）。
`cra`、`crb` 不在其中，持久層 `ComplexFindUtilImpl` 也只用到 `ty` 和 `lim`。

**預期**：`?fu=1&ty=4&cra=...` 不會報錯，但 `cra` 被忽略，回傳 container 底下**全部**的 contentInstance。
Discovery 補回要改成：用 `fu=1&ty=4` 拿到全部 URI，再在 App 端依 resourceID 或 `ct` 過濾，或配合 container 的 `mni` 控制數量。
代價是補回流量會隨 container 內的告警數成長，這正好是要量的「流量代價」。

## 6. 建立訂閱時會先送驗證請求

`Notifier.performVerificationRequest`：若 notificationURI 不等於建立者自己，OM2M 會先送一個 `vrq=true` 的 NOTIFY，
失敗就讓建立訂閱失敗。所以**建立訂閱時接收端必須在線**，App 斷線中無法重建訂閱，要等連上後再建。

## 實測對照表

三版都是原始碼 tag 1.4.1（commit `da120910`，Jetty 8.1.16）建置的 IN-CSE，`in-cse/in-name`，
`nbOfFailedNotificationsBeforeDeletion=3`，WSL Ubuntu-20.04，Python 3.8.10，腳本與參數相同。
本機實測都用預設帳密 `admin:admin`，只限本機，部署時會換掉。

| | 上游原版 | Lab 5 修改版 | 專案版（主實驗、部署） |
|---|---|---|---|
| 原始碼 | `~/om2m/src`，沒有本地修改 | `D:\NCKU\om2m\src`，Notifier.java 第 257–259 行 From 改成管理者、第 316–317 行註解掉 `deleteSubscription` | `~/om2m-project/src`，只套用 [no-delete-subscription.patch](../deploy/om2m/no-delete-subscription.patch)：註解掉 `deleteSubscription`，log 改成「subscription kept」 |
| 實測日期 | 2026-12-08 | 2026-12-09 | 2026-12-09 |
| 證據 | [evidence/om2m-behavior-20261208/](evidence/om2m-behavior-20261208/README.md) | [evidence/om2m-behavior-20261209-lab5/](evidence/om2m-behavior-20261209-lab5/README.md) | [evidence/om2m-behavior-20261209-project/](evidence/om2m-behavior-20261209-project/README.md) |

三個證據資料夾都有 summary、result.json、notifications.jsonl 和 OM2M log 摘錄，README 列出每個結論對應的檔案與行號。

**注意（WSL mirrored 網路）**：這台 WSL 是 `networkingMode=mirrored`，連到沒人 listen 的 127.0.0.1 埠不會回 RST，
而是卡到逾時；接收器重開後 TCP 重傳會把卡住的 NOTIFY 送進來（實測晚 3–20 秒、順序打亂）。
所以「接收端離線」改用接收器的 `reset` 模式（accept 後送 RST）模擬，關閉 socket 的結果只當封包遲到的觀察，不當結論。

「靜態檢查預期」是對上游原版讀程式碼的推論。

| 項目 | 規格（TS-0001/0004） | 靜態檢查預期 | 上游原版實測 | Lab 5 修改版實測 | 專案版實測 |
|---|---|---|---|---|---|
| 建立訂閱時的驗證請求 | 會送 | 會送，失敗則建立失敗 | 符合：每個訂閱都先收到 `{"m2m:sgn":{"m2m:vrq":true,"m2m:sud":false}}`；nu 指向 AE 本身時建立失敗 `5204 Error during the verification request` | 相同 | 相同 |
| 通知的 From（`X-M2M-Origin`） | — | `/in-cse` | `/in-cse` | 一般通知是 `admin:admin`，驗證請求仍是 `/in-cse` | 全部是 `/in-cse`，不帶管理者帳密 |
| 通知送不到 | 依 pn / nsp / CMDH 決定是否暫存 | 不重送、不暫存 | 符合：連線被拒時 5 筆告警只有 5 次連線嘗試，沒有重送；恢復後漏掉的 0 筆補送。短暫斷線（2 筆、未達刪除）訂閱仍在、新告警收得到，但斷線中的 2 筆全部遺失 | 相同：7 筆告警 7 次連線嘗試，補送 0 筆；短暫斷線的 2 筆全部遺失 | 相同：7 筆告警 7 次連線嘗試，補送 0 筆；短暫斷線的 2 筆全部遺失 |
| 連續失敗 | 規格未要求刪除訂閱 | 超過門檻刪除訂閱 | 符合，且確認時機：門檻設 3 時，log 依序印 `increase failed notifs(0)`～`(3)`，**第 5 次連續失敗**印 `Reach the limit of failed notifs --> delete subscription`。連線被拒、回 204、回 500 三種情況都一樣；恢復後新告警收不到 | **不刪**：送滿 7 筆訂閱都還在，恢復後新告警收得到。log 從第 5 次起照樣印 `Reach the limit ... delete subscription`，但只是訊息 | **不刪**：送滿 7 筆訂閱都還在，恢復後新告警收得到。log 從第 5 次起印 `Reach the limit of failed notifs (4) --> subscription kept` |
| 接收端回 204 | 屬成功回應 | 可能算失敗 | 算失敗：與回 500 相同，第 5 次後刪除訂閱 | 一樣算失敗、累積次數，只是不刪 | 同 Lab 5 修改版 |
| pn=sendLatest / sendAllPending | 恢復可達後補送 | 接受但不補送 | 符合：建立回 `2001`，但建立與 RETRIEVE 的回應都不包含 `pn`；斷線 2 筆、恢復後補送 0 筆 | 相同 | 相同 |
| pollingChannel 建立 | 支援 | 可建立 | 符合：`2001`，回應帶 `pcu`（例：`/in-cse/pcu-446863153`） | 相同 | 相同 |
| pollingChannelURI 長輪詢 | 支援 | 5001 未實作 | 不能用，但回應碼與預期不同：RETRIEVE `<pch>/pcu` 回 `4004 Resource not found`（不是 5001） | 相同 | 相同 |
| Discovery `fu=1&ty=4` | 支援 | 可用 | 符合：`2000`，回 container 內全部 contentInstance URI | 相同 | 相同 |
| Discovery `cra` | 支援 | 被忽略 | 符合：帶 `cra` 仍回全部 4 筆（預期 3） | 相同 | 相同 |
| Discovery `lim` | 支援 | 生效 | 符合：`lim=2` 回 2 筆 | 相同 | 相同 |

## 上游新版 1.5.0 的差異（只讀原始碼，沒有實測）

課程用的 googlesource 鏡像只到 1.4.1；Eclipse GitLab 上有 2025-11-28 發布的 1.5.0，比 1.4.1 多 58 個 commit。
我比對了跟這個專題有關的程式碼：

- **Discovery 支援 `cra` 了。** 1.4.1 的 `RestHttpServlet` 不解析 `cra`，`DiscoveryController` 也沒處理 createdAfter。1.5.0 兩邊都補上了（`RestHttpServlet` 第 418 行、`DiscoveryController` 的 `findCreatedAfter`），另外加了 filterGroup；CHANGELOG 還列了 createdBefore、modifiedSince 等條件，這些我沒逐一看。換成 1.5.0 的話，Discovery 補回可以只抓斷線期間的新資料。
- **其他跟通知有關的行為都沒變。** Notifier.java 只多了一個檢查：更新失敗次數前先確認訂閱還在。不重送、不暫存、超過門檻刪訂閱都照舊。
- `pollingChannelURI` 的 RETRIEVE 仍是「not implemented」；`pendingNotification`、`notificationStoragePriority` 仍只存進資料庫；`batchNotify` 仍是 TODO。

主實驗維持 1.4.1（專案版）。以上是讀原始碼的結果，1.5.0 沒有建置或實際跑過。
