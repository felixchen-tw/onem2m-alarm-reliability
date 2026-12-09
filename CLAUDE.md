# CLAUDE.md

oneM2M 期末專題：「斷線也不漏接：NAT 後方邊緣場域的 oneM2M 告警可靠遞送」。一人組，作者 Felix。

**開始任何工作前先讀 `docs/PLAN.md`**（題目、做法、架構、資源樹、指標、時程），以及 `docs/om2m-static-findings.md`（OM2M 1.4.1 已知行為）。

## 溝通與寫作

- 全程用**繁體中文**回覆、寫註解與文件。
- 文件、簡報、commit message 裡**不要用 RQ1、S4、D2 這類代號**，直接寫「OM2M 行為實測」「Discovery 主動補回」「場域上行斷線」等描述。
- 沒有實測過的東西不要寫成結論；靜態推論要標明「待實測」。不要編造數據。
- 給人看的說明文件（README、docs/ 底下的文件，最後會給教授與助教看）都要用 speak-human-tw skill 的風格寫：直接、具體、不機械；改寫既有文件前照該 skill 的規則先列清單給 Felix 確認。

## 技術約定

- 平台：Eclipse OM2M 1.4.1 的**專案版**，主實驗和部署都用它：上游只套用 `deploy/om2m/no-delete-subscription.patch`（連續失敗不刪訂閱）。不用課程 Lab 5 把通知發送者改成管理者的那處修改，因為那樣通知會帶著管理者帳密；IN-CSE 和 MN-CSE 之間的通知用 ACP 放行 `/mn-cse`（acop 16）。上游原版、Lab 5 修改版只當對照。
- 帳密：部署時每台 CSE 的 `adminRequestingEntity`、`guestRequestingEntity` 都換成強密碼，放 `.env` 或主機上，改完用新資料庫初始化。`admin:admin` 只限本機實測。上游 1.5.0 只讀過原始碼、沒有實測（Discovery 支援 `cra`，其他通知行為不變），見 `docs/om2m-static-findings.md` 最後一節。HTTP 綁定、JSON，路徑格式 `/~/<cse-id>/<cse-name>/...`，`X-M2M-Origin` 帶身分，`Content-Type: application/json;ty=N`。
- Python 3.8+（實測用 3.8.10），**優先只用標準函式庫**（告警 App 要能在 Android Termux 跑）。共用客戶端在 `tests/om2m_behavior/om2m.py`，之後會移到 `ae/`。
- 設定一律從 `.env` 讀（範本 `.env.example`）。**不要把密碼、金鑰、WireGuard 設定、原始實驗資料 commit 進 git**（見 `.gitignore`）。
- 故障注入腳本只擋特定埠，不要整台斷網（會把 SSH 一起斷掉）；每個注入都要有對應的恢復指令。
- 實驗輸出：原始資料寫到 `experiments/raw/` 或 `results/`（不進 git），整理後的 CSV／摘要才提交。

## 常用指令

```bash
# 行為實測（需要 OM2M 在跑；設定見 tests/om2m_behavior/README.md）
python3 tests/om2m_behavior/run_behavior_tests.py
# 沒有 OM2M 時用模擬 CSE 驗證腳本
python3 tests/om2m_behavior/run_behavior_tests.py --mock
# 單獨開通知接收器
python3 tests/om2m_behavior/receiver.py --port 9090
```

改完程式至少跑一次 `--mock` 確認沒壞。

## 目錄

```
deploy/          in-cse（VPS）、mn-cse（Mini PC）的 docker compose 與反向代理
ae/              感測器模擬、告警規則、告警 App
tests/           OM2M 行為實測
fault-injection/ 斷線與網路劣化腳本
experiments/     實驗矩陣與執行器
analysis/        分析與畫圖
docs/            計畫、實測紀錄、規格對照
```

## 目前狀態（12/09）

- 完成：專案骨架、OM2M 1.4.1 靜態檢查、OM2M 行為實測（結果在 `docs/om2m-static-findings.md`，證據在 `docs/evidence/om2m-behavior-20261209-project/`；上游原版和 Lab 5 修改版的對照證據在 `docs/evidence/appendix/`）
- 已定案比較的做法：直接通知（基準）、輪詢信箱（IN-CSE 上的信箱 container）、Discovery 主動補回（重連時重建訂閱、App 端依 resourceID 過濾），MQTT 選做；「CSE 補送」與原生 pollingChannel 寫成規格落差，不列入比較
- 下一步：部署 VPS 的 IN-CSE 與 Mini PC 的 MN-CSE
- 開發機（12/09 起）：MacBook（Apple Silicon），repo 在 `~/Felix-Mac/Project/onem2m-alarm-reliability`；Python 3.13、Java 23（arm64），沒有 Java 8、Maven、Docker。OM2M 不在 Mac 上編，改用 `deploy/om2m/Dockerfile` 在 Mini PC（`ssh mini-pc`，Debian 13，有 Docker）裡編譯與執行
- 先前的 WSL 環境（現在連不上，只留紀錄）：mirrored 網路、OM2M 改用 18080，專案版／Lab 5／上游原版各在 `~/om2m-project`、`~/om2m-lab5`、`~/om2m`；模擬接收端離線要用接收器的 `reset` 模式
- 安全檢核：W13 清單逐條對照寫在 `docs/PLAN.md` 第 6 節；第一條「沒有使用預設帳密；每個 AE 有自己的身分」部署時要驗證
