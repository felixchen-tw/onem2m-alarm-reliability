# 斷線也不漏接：NAT 後方邊緣場域的 oneM2M 告警可靠遞送

物聯網核心網路技術 期末專題

這個專題要處理的情況是：場域躲在 NAT 後面、對外網路會斷，MN-CSE 發出的超標告警在送到手機 App 的途中遇到斷線，不能就這樣消失。我也要量出做到「零漏接」得多付多少延遲和流量。

## 要回答的問題

1. OM2M 遇到送不到的通知會怎麼做：重送、丟掉，還是直接刪訂閱？規格裡的 `<pollingChannel>` 和 subscription 的 `pendingNotification`，它實作了沒有、跟規格差多少？
2. 斷線 30 秒到 5 分鐘時，會漏掉多少告警。斷線分兩種：App 端斷線（手機開飛航、換基地台）和場域上行斷線（家用寬頻中斷）。
3. 要做到零漏接，得多付多少流量、延遲，又會多出多少重複告警。

## 比較的做法

| 做法                  | 告警怎麼到 App                                                                                                          |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| 直接通知（基準）      | App 透過 Tailscale 連進來，CSE 直接用 HTTP NOTIFY 推給它                                                                |
| 輪詢信箱              | 告警轉寫進 IN-CSE 上 App 專屬的信箱 container，App 每 2 秒取回一次                                                      |
| Discovery 主動補回    | App 重新連上後，先確認訂閱還在（不在就重建），再用 Discovery 列出所有告警，挑出還沒收過的取回；重複的依 resourceID 去掉 |
| MQTT 持久連線（選做） | MN-CSE 與 App 都連 VPS 上的 broker，QoS 1                                                                               |

「CSE 補送」（subscription 設 `pn`）和原生 `<pollingChannel>` 長輪詢，實測在 OM2M 1.4.1 上都用不了，所以不放進比較，改當成規格和實作的落差來討論，見 [docs/om2m-static-findings.md](docs/om2m-static-findings.md)。

量測指標：漏接率、補齊時間（p50/p95）、正常延遲、重複告警數、額外流量。

## 設備與角色

| 設備              | 角色                                                                                                               |
| ----------------- | ------------------------------------------------------------------------------------------------------------------ |
| 台灣 VPS          | IN-CSE（OM2M，Docker）、信箱轉寫 AE、MQTT broker（選做）。唯一有公網 IP 的節點                                     |
| Debian 13 Mini PC | MN-CSE（OM2M，Docker）、感測器模擬 AE、告警規則 AE；場域上行斷線的故障注入（iptables、tc netem）                   |
| Android 手機      | 告警 App AE（Termux + Python），走行動數據（CGNAT 後方），透過 Tailscale 連到兩台 CSE                              |
| MacBook           | 開發、跑實驗矩陣、Demo 控制台（SSH、scrcpy 鏡像手機）、數據分析。OM2M 不在 Mac 上編，改在 Mini PC 的 Docker 裡編譯 |

## 目錄

```
deploy/          IN-CSE、MN-CSE 的部署設定（docker compose）
ae/              各個 AE：感測器模擬、告警規則、告警 App
tests/           OM2M 行為實測（第一步）
fault-injection/ 斷線與網路劣化腳本
experiments/     實驗矩陣設定與執行器（原始資料不進 git）
analysis/        數據分析與畫圖
docs/            實測紀錄、規格對照
```

## 目前進度

- [x] 專案骨架、[開發用計畫書](docs/PLAN.md)
- [x] OM2M 1.4.1 原始碼層級的靜態檢查，見 [docs/om2m-static-findings.md](docs/om2m-static-findings.md)
- [x] OM2M 行為實測腳本，見 [tests/om2m_behavior/](tests/om2m_behavior/)
- [x] 在 WSL 的 OM2M 上跑完行為實測、填好規格對照表（測的是專案版 OM2M，只改「連續失敗不刪訂閱」，見 [deploy/om2m/](deploy/om2m/README.md)；證據在 [docs/evidence/om2m-behavior-20261209-project/](docs/evidence/om2m-behavior-20261209-project/README.md)），也依結果決定了要比較哪些做法
- [x] VPS 的 IN-CSE 與 Mini PC 的 MN-CSE 部署完成，兩台之間和手機都走 Tailscale，埠只開在 Tailscale 上
- [x] 三種做法實作、故障注入、實驗執行器，見 [experiments/](experiments/README.md)
- [x] 12/22 跑完完整實驗：3 種做法 × 3 種斷線情境 × 3 種時長，共 5 輪 105 組，摘要在 [experiments/results/summary.csv](experiments/results/summary.csv)
- [x] 課程 W13 安全檢核表逐條對照，見 [docs/PLAN.md](docs/PLAN.md) 第 6 節
- [x] 分析與 Demo

## 快速開始：OM2M 行為實測

需要 Python 3.8 以上（實測用 3.8.10），只用標準函式庫。

用 conda 建環境，Python 跟部署的 AE 容器一樣是 3.13.18，另外裝畫圖要用的 matplotlib：

```bash
conda env create -f environment.yml
conda activate onem2m-alarm
```

手機的 Termux 不用 conda，直接用 Termux 的 Python 就能跑告警 App。

```bash
cp .env.example .env          # 填入 CSE 位址與帳密
# 1. 先啟動 OM2M IN-CSE（Lab 環境即可，預設 http://127.0.0.1:8080）
# 2. 執行全部實測，結果寫到 tests/om2m_behavior/results/
python3 tests/om2m_behavior/run_behavior_tests.py

# 沒有 OM2M 時，可以先用內建的模擬 CSE 確認腳本能跑
python3 tests/om2m_behavior/run_behavior_tests.py --mock
```

詳見 [tests/om2m_behavior/README.md](tests/om2m_behavior/README.md)。

部署好兩台 CSE 之後，跑完整實驗：

```bash
python3 experiments/run_matrix.py --reps 5
```

流程和輸出見 [experiments/README.md](experiments/README.md)。
