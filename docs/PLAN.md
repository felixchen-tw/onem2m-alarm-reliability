# 專題計畫書（開發用版本）

> 題目：**斷線也不漏接：NAT 後方邊緣場域的 oneM2M 告警可靠遞送**
> 課程：物聯網核心網路技術（oneM2M），一人組。正式 Proposal 另有文件版，本檔是給開發時對照用的濃縮版。

## 1. 一句話

在 NAT 後方、上行會中斷的邊緣場域，結合 oneM2M 的通知機制與 Discovery 主動補回，讓超標告警在斷線恢復後零漏接，並量化延遲與流量代價。

## 2. 問題

oneM2M 的通知預設是「送出就算」：Hosting CSE 把 NOTIFY 送到 notificationURI，對方收不到，這則告警就可能消失。真實場域有兩種收不到：

- **App 端斷線**：手機在行動網路（CGNAT）後方，進電梯、換基地台時短暫離線
- **場域上行斷線**：家用寬頻或 4G 中斷，MN-CSE 在地照常運作、照常產生告警，但送不出去

規格準備了 `<pollingChannel>`、subscription 的 `pendingNotification`（pn）與 `notificationStoragePriority`、CMDH 等機制，但開源實作支援到哪、在兩種斷線下有沒有效，沒有人在同一環境驗證過。

### 要回答的三個問題

1. **OM2M 實際怎麼處理收不到的通知**（重送、丟棄、刪訂閱？pollingChannel、pn 支援到什麼程度？與規格差多少？）
2. **兩種斷線、30 秒到 5 分鐘下，各做法的漏接率與「恢復到全部補齊」的時間**
3. **達成零漏接要付出多少額外流量、延遲與重複告警**

預期貢獻：一份有數據支撐的建議做法「通知為主、Discovery 補回為輔、以 resourceID 去重」，以及一份 OM2M 與規格落差的實測紀錄。

## 3. 比較的做法（12/08 依 OM2M 行為實測定案）

| 做法 | 告警怎麼到 App | 預期：App 端斷線 | 預期：場域上行斷線 |
|---|---|---|---|
| 直接通知（基準） | App 經 WireGuard 可達，MN-CSE 直接 HTTP NOTIFY | 漏接 | 漏接 |
| 輪詢信箱 | MN 的訂閱通知轉寫進 IN-CSE 上 App 專屬的信箱 container，App 長輪詢或定期 RETRIEVE | 不漏（信箱代存） | 漏接（MN 送不到 IN，且連續失敗後訂閱被刪） |
| Discovery 主動補回 | App 重連後檢查並重建訂閱，用 Discovery 列出 ALARM 底下全部告警 URI，在 App 端依 resourceID 過濾出漏掉的，逐筆取回並去重 | 不漏 | 不漏，代價是查詢流量與補回延遲 |
| MQTT 持久連線（選做） | MN-CSE 與 App 都連 VPS 上的 broker，QoS 1、persistent session | 不漏（broker 代存） | 取決於 MN 端 client 是否暫存 |

Discovery 補回不依賴 CSE 實作細節：告警早已寫進 MN-CSE 的 ALARM container，只要資料在資源樹上就查得回來。

> **定案依據**（OM2M 行為實測，見 `docs/om2m-static-findings.md` 的實測對照表與 `docs/evidence/om2m-behavior-20261208/`）：
> OM2M 1.4.1 通知失敗不重送、不暫存，門檻 3 時第 5 次連續失敗刪除訂閱；`pn` 被接受但沒有作用；pollingChannelURI 讀取回 4004，不能長輪詢；Discovery 的 `cra` 被忽略、`lim` 有效。
> 因此：
> - 「CSE 補送」（訂閱設 `pn`）從比較中移除，寫成規格落差。
> - 原生 `<pollingChannel>` 不可用，「輪詢通道」改為 IN-CSE 上的信箱 container。
> - Discovery 補回不用 `cra`，改為列出全部 URI 後在 App 端依 resourceID 過濾，並在重連時檢查並重建訂閱。

## 4. 系統架構與設備

三個網路位置，只有 VPS 有公網 IP，所有連線都由 NAT 內往外發起。

| 位置 | 設備 | 節點與元件 |
|---|---|---|
| 家中（NAT 後） | Debian 13 Mini PC | MN-CSE（OM2M，Docker）、感測器模擬 AE ×4、告警規則 AE；場域上行斷線故障注入（iptables、tc netem） |
| 公網 | 台灣 VPS | IN-CSE（OM2M，Docker）、TLS 反向代理（只開 443）、WireGuard 中樞、MQTT broker（選做） |
| 行動網路（CGNAT 後） | Android 手機 | 告警 App AE（Termux + Python），走行動數據；App 端斷線用飛航模式 |
| 家中 | Windows PC（WSL） | 開發、OM2M 行為實測（本地起 OM2M）、本地重現拓樸的備案 |
| — | MacBook Air | Demo 控制台（SSH、scrcpy 鏡像手機、OM2M 網頁介面）、數據分析 |

### 資源樹（MN-CSE）

```
mn-cse <CSEBase>
├─ acp-admin / acp-sensor-<裝置> / acp-rule / acp-alarm / acp-viewer   <ACP>
├─ AE-PowerMeter-F1-01 <AE>
│  ├─ DATA   <container>   功率，每 1 分鐘，mni=1440
│  │  └─ sub-rule <subscription> → AE-AlarmRule
│  └─ ENERGY <container>   累積度數，每 15 分鐘
├─ AE-PowerMeter-F2-01 …（同上）
├─ AE-THSensor-F1-01 / F2-01   溫溼度
└─ AE-AlarmRule <AE>
   └─ ALARM <container>    超標事件，mni=1000，mia=30 天
      └─ sub-app <subscription>
           nu  = 告警 App（依做法而定）
           enc = net:[3]（只通知新增子資源）

IN-CSE（VPS）
in-cse <CSEBase>
└─ AE-AlarmApp <AE>
   └─ MAILBOX <container>   輪詢信箱做法的告警落點（OM2M 的 pollingChannel 不能長輪詢，改用這個）
```

### 告警內容格式（contentInstance 的 con）

```json
{"seq": 123, "t_gen": 1733650000.123, "src": "AE-PowerMeter-F1-01", "metric": "power_w", "value": 5230, "threshold": 5000}
```
`seq` 是告警規則 AE 遞增的序號，用來算漏接率；`t_gen` 是產生時間（秒，epoch），用來算延遲。

### 關鍵機制

- **Discovery 補回**：App 記下已收到的 resourceID 集合與最後 `ct`；重連後送 `fu=1&ty=4` 到 ALARM（OM2M 忽略 `cra`，所以不帶），取得全部 URI 清單，對不在集合裡的逐筆 RETRIEVE（兩階段）。清單大小由 ALARM 的 `mni` 控制。
- **去重**：通知與補回可能同時送到同一筆告警，以 contentInstance 的 resourceID 去重，並記錄重複次數。
- **訂閱存活檢查**：OM2M 連續失敗後會刪訂閱，App 重連時檢查 `sub-app` 是否存在，不在就重建（建立時接收端必須在線，因為 OM2M 會先送驗證請求）。
- **門檻判斷**：放在告警規則 AE，因為 `eventNotificationCriteria` 不能比較內容數值。
- **故障注入**：App 端斷線在 App 腳本或手機上切斷；場域上行斷線在 Mini PC 用 iptables 只擋往 VPS 的埠（不要整台斷網）；`tc netem` 加延遲與掉包。全部腳本化、可重複。
- **部署**：IN 與 MN 各一個 docker compose，README 可一鍵重現。

## 5. 驗證計畫

### OM2M 行為實測（最先做）

`tests/om2m_behavior/run_behavior_tests.py`，測項 T0–T6，產出「規格 vs. OM2M」對照表。結果決定第 3 節哪些做法成立。

### 對照實驗

做法 × 斷線情境（正常、App 端斷線、場域上行斷線）× 斷線時長（30 秒、1 分鐘、5 分鐘）。每組以固定速率觸發告警（每 5 秒一筆），每種組合重複 5 次（時間不夠降為 3 次）。

| 指標 | 量測方式 | 成功標準 |
|---|---|---|
| 漏接率 | （觸發數 − App 收到的不重複序號數）÷ 觸發數 | Discovery 補回在所有斷線情境皆為 0% |
| 補齊時間 | 網路恢復 → 漏掉的告警全部到達，報 p50、p95 | Discovery 補回的 p95 低於 5 秒 |
| 正常延遲 | 告警產生 → App 收到，報 p50、p95；同機計時或 NTP 校時 | 加上補回機制後增加不超過 10% |
| 重複告警 | 去重前收到的重複筆數 | 去重後 0 筆 |
| 額外流量 | VPS 端 tcpdump，分「閒置每小時」與「每次恢復」 | 只報告，不設門檻 |

所有數據報分位數與變異，異常值如實討論。

### 時間不夠時的砍法

依序砍 MQTT、砍 5 分鐘斷線、砍 App 端斷線；最低限度保留「直接通知 vs. Discovery 補回 × 正常與場域上行斷線」這一組對照。

## 6. 安全設計（摘要）

- 改掉 OM2M 預設 `admin:admin`；CSE 不直接對外，只經反向代理，對外只開 443
- 每個 AE 有自己的 AE-ID：CAdmin、CPM-F1-01、CPM-F2-01、CTH-F1-01、CTH-F2-01、CAlarmRule、CAlarmApp、CViewer
- ACP（acop：C=1 R=2 U=4 D=8 N=16 Disc=32）：
  - acp-admin：CAdmin → 63
  - acp-sensor-〈裝置〉：該裝置 AE → 3（C+R）
  - acp-rule：CAlarmRule → 18（R+N）
  - acp-alarm：CAlarmRule → 3；CAlarmApp → 50（R+N+Disc，Discovery 補回必需）
  - acp-viewer：CViewer → 34（R+Disc）
  - 所有 ACP 的 pvs：CAdmin → 63
- 密碼、WireGuard 金鑰放 `.env` 或 `/etc/wireguard/`，不進 git

## 7. 時程（以 12/31 W17 週四 Demo 為準，全部內容在那之前完成）

可用時間：週二下午、週三、週四早上、週六。任務已排進 Notion Tasks（Project「物聯網核心網路技術」，名稱以 `TP-` 開頭）。

| 日期 | 工作 |
|---|---|
| 12/08（二） | 專案骨架、OM2M 行為實測腳本 ✅ |
| 12/09（三） | VPS 架 IN-CSE + TLS + WireGuard；Mini PC 架 MN-CSE 並註冊 |
| 12/10（四） | 繳交 Proposal |
| 12/12（六） | 在 WSL 的 OM2M 跑行為實測 T0–T6 |
| 12/15（二） | 行為實測結論、決定最終比較的做法 |
| 12/16（三） | Discovery 補回、告警規則 AE、感測器模擬 |
| 12/17（四） | ACP 與各 AE 身分 |
| 12/19（六） | 故障注入腳本、Android 告警 App AE |
| 12/22（二） | 實驗執行器、試跑一輪 |
| 12/23（三） | 跑完整實驗矩陣 |
| 12/24（四） | Mac Demo 環境 |
| 12/26（六） | 分析與圖表 |
| 12/29–12/30 | Demo 簡報、彩排、錄備援影片、README 一鍵啟動 |
| 12/31（四） | 所有內容完成（可能 Demo） |
| 1/07 | 若 Demo 未提前則此時 Demo；書面報告 1/14 繳交 |

## 8. 評分重點（W18 規準）

問題與目標 15%、系統設計 25%、實作完整度 25%（不只 happy path，要處理錯誤與邊界）、評估與數據 20%（至少一組對照實驗，報分位數與變異）、表達與問答 15%。
Demo 當天要有：Docker 一鍵啟動、預錄備援影片、README 可讓別人重現。未完成的部分誠實寫出不扣分。
加分項：找到 OM2M 的實際缺陷，或對規格提出改進建議。
