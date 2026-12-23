# 專題計畫書（開發用版本）

> 題目：**斷線也不漏接：NAT 後方邊緣場域的 oneM2M 告警可靠遞送**
> 課程：物聯網核心網路技術（oneM2M）。正式 Proposal 另有文件版，這份是開發時對照用的濃縮版。

## 1. 一句話

場域在 NAT 後方、對外網路會斷。平常用 oneM2M 的通知送告警，斷線恢復後再用 Discovery 把漏掉的補回來，目標是零漏接；同時量出這樣做多花的延遲和流量。

## 2. 問題

oneM2M 的通知預設是「送出就算」：Hosting CSE 把 NOTIFY 送到 notificationURI，對方收不到，這則告警就可能消失。真實場域有兩種收不到：

- **App 端斷線**：手機在行動網路（CGNAT）後方，進電梯、換基地台時短暫離線
- **場域上行斷線**：家用寬頻或 4G 中斷，MN-CSE 在地照常運作、照常產生告警，但送不出去

規格準備了 `<pollingChannel>`、subscription 的 `pendingNotification`（pn）與 `notificationStoragePriority`、CMDH 等機制，但開源實作支援到哪、在兩種斷線下有沒有效，我沒有找到在同一個環境下驗證過的資料。

### 要回答的三個問題

1. OM2M 實際怎麼處理收不到的通知（重送、丟棄、刪訂閱？pollingChannel、pn 支援到什麼程度？與規格差多少？）
2. 兩種斷線、各持續 30 秒到 5 分鐘時，各做法會漏掉多少告警、從恢復到全部補齊要多久
3. 達成零漏接要付出多少額外流量、延遲與重複告警

預期最後交出兩樣東西：一是有數據支持的建議做法「通知為主、Discovery 補回為輔、以 resourceID 去重」；二是 OM2M 和規格落差的實測紀錄。

## 3. 比較的做法（12/08 依 OM2M 行為實測定案）

| 做法 | 告警怎麼到 App | 預期：App 端斷線 | 預期：場域上行斷線 |
|---|---|---|---|
| 直接通知（基準） | App 經 Tailscale 可達，MN-CSE 直接 HTTP NOTIFY 到 App 的 Tailscale IP | 約 1 分鐘內只是晚到，更久就漏接 | 約 1 分鐘內只是晚到，更久就漏接 |
| 輪詢信箱 | MN 的訂閱通知轉寫進 IN-CSE 上 App 專屬的信箱 container，App 長輪詢或定期 RETRIEVE | 不漏（信箱代存） | 短斷線只是晚到，久了漏接（MN 送不到 IN；上游原版還會在連續失敗後刪訂閱） |
| Discovery 主動補回 | App 重連後檢查並重建訂閱，用 Discovery 列出 ALARM 底下全部告警 URI，在 App 端依 resourceID 過濾出漏掉的，逐筆取回並去重 | 不漏 | 不漏，代價是查詢流量與補回延遲 |
| MQTT 持久連線（選做） | MN-CSE 與 App 都連 VPS 上的 broker，QoS 1、persistent session | 不漏（broker 代存） | 取決於 MN 端 client 是否暫存 |

12/15 各試跑一輪（每 5 秒一筆告警，不是正式數據）：

| 做法 | 斷線 | 斷線中產生 | 漏掉 | 恢復後多久到齊 |
|---|---|---|---|---|
| 直接通知 | App 端 1 分鐘 | 12 筆 | 0 | 33 秒 |
| 直接通知 | App 端 5 分鐘 | 60 筆 | 46 筆 | 沒有到齊 |
| 直接通知 | 場域上行 1 分鐘 | 12 筆 | 0 | 33 秒 |
| 直接通知 | 場域上行 5 分鐘 | 60 筆 | 46 筆 | 沒有到齊 |
| Discovery 補回 | App 端 5 分鐘 | 60 筆 | 0 | 1.5 秒 |
| Discovery 補回 | 場域上行 5 分鐘 | 60 筆 | 0 | 1.9 秒 |

12/19 在手機上用飛航模式各試一輪，兩個 App 並排跑（直接通知、Discovery 補回）：

| 飛航模式 | 斷線中產生 | 直接通知漏掉 | Discovery 補回漏掉 |
|---|---|---|---|
| 約 5.5 分鐘 | 30 筆 | 30 筆 | 0 |
| 約 1 分鐘 | 10 筆 | 1 筆（最早的那筆） | 0 |

手機真的斷網時，結果跟 Mac 上丟封包的模擬一致：斷 1 分鐘左右，直接通知大多只是晚到；斷得更久就全漏。

OM2M 自己不會重送，短斷線沒漏，推論是 Linux 的 TCP 在封包被丟掉時會自己重試連線約 67 秒：恢復前約 70 秒內產生的告警都有送到，更早的全漏。輪詢信箱的長時間斷線還沒測。

Discovery 補回不依賴 CSE 實作細節：告警早已寫進 MN-CSE 的 ALARM container，只要資料在資源樹上就查得回來。

告警 App 只寫一份 Python 腳本，只用標準函式庫，同一份程式在 MacBook 和手機的 Termux 都能跑，三種做法用參數切換。每收到一筆告警就記下序號和收到時間，之後拿來算漏接率和延遲。

為什麼這樣定：OM2M 行為實測（見 `docs/om2m-static-findings.md` 的實測對照表與 `docs/evidence/om2m-behavior-20261209-project/`）發現，OM2M 通知失敗不重送、不暫存；`pn` 被接受但沒有作用；pollingChannelURI 讀取回 4004，不能長輪詢；Discovery 的 `cra` 被忽略、`lim` 有效。所以「CSE 補送」拿掉，改寫成規格落差；原生 `<pollingChannel>` 用不了，輪詢改用 IN-CSE 上的信箱 container；Discovery 補回不帶 `cra`，改成列出全部 URI 再由 App 依 resourceID 過濾，重連時也要檢查並重建訂閱。

### 用哪個版本的 OM2M（12/09 定案）

主實驗和部署都用**專案版**：上游 OM2M 1.4.1 只套用 `deploy/om2m/no-delete-subscription.patch`，也就是「連續失敗不刪訂閱」這一處。編譯方式見 `deploy/om2m/README.md`。

為什麼要改：上游原版連續失敗 5 次就刪訂閱；課程 Lab 5 的版本雖然不刪，卻讓管理者帳密跟著每一則通知送出去。兩者的證據放在 `docs/evidence/appendix/`，說明見 `docs/om2m-static-findings.md` 的「為什麼要改 OM2M」。

IN-CSE 和 MN-CSE 之間的通知用 ACP 放行：在 IN-CSE 收件的資源掛一個 ACP，`acor` 放 `/mn-cse`，`acop` 給 16（只有 NOTIFY），做法跟課程的 `lab5_acp.py` 相同。這一步還沒在 IN 加 MN 的環境實測過，部署時要先確認通知送得到。

## 4. 系統架構與設備

三個網路位置，只有 VPS 有公網 IP，所有連線都由 NAT 內往外發起。VPS、Mini PC、MacBook 都在同一個 Tailscale 網路上，IN-CSE 和 MN-CSE 之間的註冊與通知走 Tailscale（OM2M 這兩段寫死用 `http://`，不能直接開在公網）。

| 位置 | 設備 | 節點與元件 |
|---|---|---|
| 家中（NAT 後） | Debian 13 Mini PC | MN-CSE（OM2M，Docker）、感測器模擬 AE ×4、告警規則 AE；場域上行斷線故障注入（iptables、tc netem） |
| 公網 | 台灣 VPS | IN-CSE（OM2M，Docker）、信箱轉寫 AE、MQTT broker（選做） |
| 行動網路（CGNAT 後） | Android 手機 | 告警 App AE（Termux + Python），走行動數據並裝 Tailscale；Demo 與真機驗證用，App 端斷線用飛航模式 |
| 家中 | Windows PC（WSL） | 12/08 的 OM2M 行為實測在這台做；12/09 起開發移到 MacBook |
| — | MacBook Air | 開發、對照實驗的告警 App、Demo 控制台（SSH、scrcpy 鏡像手機、OM2M 網頁介面）、數據分析 |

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
      └─ sub-app-〈名稱〉 <subscription>   每個 App 一個，同一台並排兩個也不會互相蓋掉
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
- **訂閱存活檢查**：上游原版的 OM2M 連續失敗後會刪訂閱（專案版不會，但保留這個檢查，換到上游版本也能用），App 重連時檢查自己的訂閱是否存在，不在就重建（建立時接收端必須在線，因為 OM2M 會先送驗證請求）。
- **門檻判斷**：放在告警規則 AE，因為 `eventNotificationCriteria` 不能比較內容數值。
- **故障注入**：兩種斷線都在 Mini PC 用 iptables 丟封包，只擋特定的埠（不要整台斷網）。App 端斷線擋 MN-CSE 和 App 之間，場域上行斷線再加上 MN-CSE 往 IN-CSE；輪詢信箱是 App 向 VPS 拿告警，所以 App 端斷線時 App 也要停止輪詢。不用「立刻拒絕連線」來模擬，因為手機真的斷網時封包是直接消失，TCP 會重試一段時間，兩者的漏接情形不一樣；`tc netem` 加延遲與掉包。全部腳本化、可重複。
- **部署**：IN 與 MN 各一個 docker compose，README 可一鍵重現。

## 5. 驗證計畫

### OM2M 行為實測（最先做）

`tests/om2m_behavior/run_behavior_tests.py`，測項 T0–T6，產出「規格 vs. OM2M」對照表。已在專案版完成（12/09），結果已經用來定下第 3 節的做法。

### 對照實驗

做法 × 斷線情境（正常、App 端斷線、場域上行斷線）× 斷線時長（30 秒、1 分鐘、5 分鐘）。三種時長都保留：30 秒和 1 分鐘看告警晚到多久，5 分鐘看漏掉多少。每組以固定速率觸發告警（每 5 秒一筆），每種組合重複 5 次（時間不夠降為 3 次）。

完整矩陣約 135 輪，告警 App 跑在 MacBook 上，斷線的開始和長度由腳本控制，runner 可以整晚自動跑完。手機切飛航模式要人操作、時間抓不準，所以手機只做真機驗證：每種做法挑一個情境跑 3 到 5 次，確認 MacBook 上量到的結果在真的行動網路上也成立。手機上要開 `termux-wake-lock`，並把 Termux 和 Tailscale 排除在電池最佳化之外，免得省電讓 App 睡著。

| 指標 | 量測方式 | 成功標準 |
|---|---|---|
| 漏接率 | （觸發數 − App 收到的不重複序號數）÷ 觸發數 | Discovery 補回在所有斷線情境皆為 0% |
| 補齊時間 | 網路恢復 → 漏掉的告警全部到達，報 p50、p95 | Discovery 補回的 p95 低於 5 秒 |
| 正常延遲 | 告警產生 → App 收到，報 p50、p95；同機計時或 NTP 校時 | 加上補回機制後增加不超過 10% |
| 重複告警 | 去重前收到的重複筆數 | 去重後 0 筆 |
| 額外流量 | VPS 端 tcpdump，分「閒置每小時」與「每次恢復」 | 只報告，不設門檻 |

所有數據報分位數與變異，異常值如實討論。

### 時間不夠時的取捨

依序拿掉 MQTT、5 分鐘斷線、App 端斷線；至少保留「直接通知 vs. Discovery 補回 × 正常與場域上行斷線」這一組對照。

## 6. 安全設計（摘要）

- 改掉 OM2M 預設帳密：每台 CSE 的 `config.ini` 裡 `adminRequestingEntity` 和 `guestRequestingEntity` 都換成強密碼，值只放 `.env` 或主機上。OM2M 只在第一次初始化時用這兩個值建立預設 ACP，所以改完要用新的資料庫啟動。
- CSE 不對公網開放，也不架 TLS 反向代理：IN-CSE、MN-CSE、告警 App 之間的連線都走 Tailscale，傳輸由 WireGuard 加密
- 已知限制：OM2M 只看 AE-ID，沒有密碼，所以 Tailscale 內的裝置都能冒用別人的 AE-ID。能連到 CSE 的裝置由 Tailscale 管
- 通知不帶管理者帳密：用專案版 OM2M，IN-CSE 和 MN-CSE 之間的通知用 ACP 放行 `/mn-cse`（acop 16，只有 NOTIFY）
- 本機行為實測用的 `admin:admin` 只限本機，不對外
- 每個 AE 有自己的 AE-ID：CAdmin、CPM-F1-01、CPM-F2-01、CTH-F1-01、CTH-F2-01、CAlarmRule、CAlarmApp、CViewer
- ACP（acop：C=1 R=2 U=4 D=8 N=16 Disc=32）：
  - acp-admin：CAdmin → 63
  - acp-sensor-〈裝置〉：該裝置 AE → 3（C+R）
  - acp-rule：CAlarmRule → 18（R+N）
  - acp-alarm：CAlarmRule → 3；CAlarmApp → 51（C+R+N+Disc）。Disc 給 Discovery 補回用，C 給 App 重建自己的訂閱用；OM2M 分不出「建訂閱」和「寫資料」，所以 App 也能寫入假告警
  - acp-viewer：CViewer → 34（R+Disc）
  - 所有 ACP 的 pvs：CAdmin → 63
- 兩台都用專門的 `om2m` 帳號部署，不用 root。VPS 上 om2m 在 docker 群組；Mini PC 上還跑著其他服務，所以 MN-CSE 用 om2m 的 rootless Docker，碰不到其他容器
- 兩台 CSE 的埠只綁在 Tailscale IP，公網連不到
- 密碼只放在各主機的 `.env`（權限 600），不進 git

### W13 安全檢核清單對照

出處：課程 W13 簡報第 21 頁「實務安全檢核清單（Term Project 適用）」，這份清單會出現在 Term Project 的評分表裡。12/22 逐條對照完，能實測的都實測過；mbs、mia、exc 的實測腳本是 `tests/om2m_behavior/limits_check.py`，結果在 `docs/evidence/limits-20261222/`。

| 檢核項目 | 怎麼做到 | 怎麼驗證 | 狀態 |
|---|---|---|---|
| 沒有使用預設帳密；每個 AE 有自己的身分 | `adminRequestingEntity`、`guestRequestingEntity` 換成強密碼並用新資料庫初始化；通知不帶管理者帳密（專案版 OM2M）；每個 AE 用上面列的 AE-ID，權限由各自的 ACP 給 | 用 `admin:admin`、`guest:guest` 打 VPS 上的 CSE 都要被拒絕；抓一則通知看 `X-M2M-Origin` 是 CSE 自己的 ID；列出 AE 確認每個 AE-ID 都不一樣 | 完成：12/09 在 VPS 和 Mini PC 上驗證，預設帳密都回 4103，MN 送到 IN 的通知 `X-M2M-Origin` 是 `/mn-cse`（`deploy/verify_deploy.py`，證據在 `docs/evidence/deploy-20261209/`）。12/15 各 AE 用自己的 AE-ID 註冊，15 項允許／拒絕檢查全過（`ae/setup_tree.py --check`） |
| 金鑰或憑證不在程式碼中，且已加入 .gitignore | 帳密只放各主機的 `.env`（權限 600），repo 只有空白範本 `.env.example`；`.gitignore` 擋掉 `.env`、金鑰、憑證、WireGuard 設定 | 用 `git check-ignore` 確認三個 `.env` 都被擋；掃過整個 git 歷史，只找到空白範本 | 完成（12/22） |
| 每個 container 都有明確的 acpi，不依賴預設政策 | `ae/setup_tree.py` 建立每個 AE 和 container 時都指定 acpi | 用管理者身分讀回：MN-CSE 的 5 個 AE、7 個 container，IN-CSE 的 2 個 AE 和 MAILBOX 都掛著自己的 ACP | 完成（12/22）。例外是 OM2M 自帶的範例 AE `SDT_IPE`，只用預設 ACP |
| 最小權限：訂閱者只有 50，訪客只有 34，寫入者不給 DELETE | 見上面的 ACP 清單。CViewer 34；感測器 3、告警規則 3、CMailbox 1，寫入者都沒有 DELETE | 讀回 8 個 ACP 的 pv；`ae/setup_tree.py --check` 的 15 項允許／拒絕全過 | 完成，有一處偏離：App 在 ALARM 是 51 而不是 50，多了建立，才能自己重建訂閱；代價是 App 也能寫入假告警 |
| selfPrivileges 保留了管理員身分 | 每個 ACP 的 pvs 都給管理者 63 | 讀回 8 個 ACP，pvs 都有管理者 63 | 完成（12/22） |
| 至少在對外的介面啟用 TLS（若環境允許） | 不另外架 TLS。OM2M 的 CSE 之間寫死用 `http://`，所以把整段連線放進 Tailscale，由 WireGuard 加密；埠只綁在 Tailscale IP | 從公網連 VPS 的 8080 要連不到；手機關掉 Tailscale 後也要連不到 | 完成：12/15 從公網連 VPS 的 8080 連不到；12/22 手機關掉 Tailscale 後，連 MN-CSE 的 8282、IN-CSE 的 8080 都在 5 秒後逾時 |
| 說明哪些段落是明文、風險為何 | 跨主機的連線（MN-CSE 到 IN-CSE、CSE 到 App）都走 Tailscale，有加密。明文 HTTP 只在同一台主機的 Docker 網路裡：Mini PC 上感測器、告警規則到 MN-CSE，VPS 上信箱轉寫到 IN-CSE | 對照 compose 設定與實際連線位址 | 完成（12/22）。風險：主機被入侵就看得到明文；而且 OM2M 只看 AE-ID 不驗密碼，Tailscale 內的裝置都能冒用別人的 AE-ID |
| 訂閱設有 enc 過濾與 exc 上限，避免通知風暴 | 所有訂閱都設 `enc` 只通知新增的 contentInstance（net 3）。exc 沒設，因為 OM2M 1.4.1 不執行它 | 實測：訂閱設 exc 2、連寫 4 筆，4 筆都送出通知，訂閱也還在 | 部分完成：enc 有效；exc 是 OM2M 和規格的落差。通知量改靠告警規則 AE 只在超過門檻時寫入 |
| container 設有 mni / mbs / mia，避免資源耗盡 | 每個 container 都設 mni；mbs、mia 也設了，但 OM2M 1.4.1 不執行 | 實測：mni 有效；mbs 設 200 位元組，寫到 316 位元組都沒被擋或刪掉；mia 設 5 秒，10 秒後 4 筆都還在 | 部分完成：真正擋住資源耗盡的只有 mni；mbs、mia 是 OM2M 和規格的落差 |
| 關鍵操作有記錄，事後可追查誰在何時做了什麼 | OM2M 的 `log.out` 會記每個請求的時間、操作、目標、發起身分和結果碼 | 讀過 MN-CSE 的 log：AE 的每次讀寫都看得到 `from=` 和結果碼 | 部分完成。限制：log 只留 10 MB 兩份，大約 15 小時就被覆蓋；而且管理者身分是 `帳號:密碼`，密碼會明文寫進 log |

## 7. 時程（12/31 W17 週四 Demo）

可用時間：週二下午、週三、週四早上、週六；12/12–12/13 週末沒空。

| 日期 | 工作 |
|---|---|
| 12/08（二） | 專案骨架、OM2M 行為實測、決定比較的做法（已完成） |
| 12/09（三） | VPS 架 IN-CSE；Mini PC 架 MN-CSE 並註冊；兩台走 Tailscale（已完成） |
| 12/10（四） | 繳交 Proposal（已完成） |
| 12/15（二下午） | 感測器模擬、告警規則 AE；告警 App（Mac 版）三種做法、ACP 與各 AE 身分、故障注入腳本也提前做完（已完成） |
| 12/19（六） | App 搬到手機 Termux（已完成） |
| 12/22（二下午） | 實驗執行器、W13 安全檢核表；完整實驗矩陣也提前在當晚跑完，並補量額外流量（已完成） |
| 12/23（三） | Mac Demo 環境：scrcpy 投手機畫面、視窗排版、Demo 流程試走一次 |
| 12/24（四早上） | 檢查數據（下午有課） |
| 12/26（六） | 分析與圖表；手機真機驗證 |
| 12/29（二下午） | Demo 簡報 |
| 12/30（三） | 彩排、錄備援影片、README 一鍵啟動 |
| 12/31（四） | Demo |
| 1/14 | 繳交書面報告 |

## 8. 評分重點（W18 規準）

問題與目標 15%、系統設計 25%、實作完整度 25%（不只正常流程，也要處理錯誤和邊界情況）、評估與數據 20%（至少一組對照實驗，報分位數與變異）、表達與問答 15%。
Demo 當天要有：Docker 一鍵啟動、預錄備援影片、README 可讓別人重現。未完成的部分誠實寫出不扣分。
加分項：找到 OM2M 的實際缺陷，或對規格提出改進建議。
