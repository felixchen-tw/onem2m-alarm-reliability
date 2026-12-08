# 斷線也不漏接：NAT 後方邊緣場域的 oneM2M 告警可靠遞送

物聯網核心網路技術 期末專題（一人組）

**一句話目標**：在 NAT 後方、上行會中斷的邊緣場域，讓 MN-CSE 產生的超標告警在送往手機 App 的路上即使斷線也不會消失，並量出達成「零漏接」要付出的延遲與流量代價。

## 要回答的問題

1. **OM2M 實際怎麼處理送不到的通知**：重送、丟棄，還是刪掉訂閱？`<pollingChannel>` 和 subscription 的 `pendingNotification` 有沒有實作？和規格差多少？
2. **兩種斷線下會漏掉多少告警**：App 端斷線（手機飛航、換基地台）與場域上行斷線（家用寬頻中斷），斷線 30 秒到 5 分鐘。
3. **零漏接的代價**：額外流量、延遲、重複告警。

## 比較的做法

| 做法 | 告警怎麼到 App |
|---|---|
| 直接通知（基準） | App 經 WireGuard 變得可達，CSE 直接 HTTP NOTIFY |
| 輪詢信箱 | 告警轉寫進 IN-CSE 上 App 專屬的信箱 container，App 長輪詢或定期取回 |
| Discovery 主動補回 | App 重連後檢查並重建訂閱，用 Discovery 列出全部告警，依 resourceID 過濾出漏掉的並去重 |
| MQTT 持久連線（選做） | MN-CSE 與 App 都連 VPS 上的 broker，QoS 1 |

「CSE 補送」（subscription 設 `pn`）與原生 `<pollingChannel>` 長輪詢在 OM2M 1.4.1 上實測不可用，不列入比較，寫成規格落差，見 [docs/om2m-static-findings.md](docs/om2m-static-findings.md)。

量測指標：漏接率、補齊時間（p50/p95）、正常延遲、重複告警數、額外流量。

## 設備與角色

| 設備 | 角色 |
|---|---|
| 台灣 VPS | IN-CSE（OM2M，Docker）、TLS 反向代理、WireGuard 中樞、MQTT broker（選做）。唯一有公網 IP 的節點 |
| Debian 13 Mini PC | MN-CSE（OM2M，Docker）、感測器模擬 AE、告警規則 AE；場域上行斷線的故障注入（iptables、tc netem） |
| Android 手機 | 告警 App AE（Termux + Python），走行動數據（CGNAT 後方） |
| Windows PC（WSL） | 開發、OM2M 行為實測、本地重現拓樸的備案環境 |
| MacBook Air | Demo 控制台（SSH、scrcpy 鏡像手機）、數據分析 |

## 目錄

```
deploy/          IN-CSE、MN-CSE 的部署設定（docker compose、反向代理）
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
- [x] 在 WSL 的 OM2M 上實際跑行為實測，填寫規格對照表（證據見 [docs/evidence/om2m-behavior-20261208/](docs/evidence/om2m-behavior-20261208/README.md)），並據此定案比較的做法
- [ ] VPS 與 Mini PC 部署、跨公網註冊
- [ ] 各做法實作、故障注入、實驗矩陣
- [ ] 分析與 Demo

## 快速開始：OM2M 行為實測

需要 Python 3.9 以上，只用標準函式庫。

```bash
cp .env.example .env          # 填入 CSE 位址與帳密
# 1. 先啟動 OM2M IN-CSE（Lab 環境即可，預設 http://127.0.0.1:8080）
# 2. 執行全部實測，結果寫到 tests/om2m_behavior/results/
python3 tests/om2m_behavior/run_behavior_tests.py

# 沒有 OM2M 時，可以先用內建的模擬 CSE 確認腳本能跑
python3 tests/om2m_behavior/run_behavior_tests.py --mock
```

詳見 [tests/om2m_behavior/README.md](tests/om2m_behavior/README.md)。
