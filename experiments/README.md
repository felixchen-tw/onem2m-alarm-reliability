# experiments：實驗矩陣與執行器

實驗矩陣：做法（直接通知、輪詢信箱、Discovery 補回）× 斷線情境（正常、App 端斷線、場域上行斷線）× 斷線時長（30 秒、1 分鐘、5 分鐘）× 重複次數。一輪 21 組，5 輪 105 組。

`run_matrix.py` 在 Mac 上跑，App 也跑在 Mac；感測器和斷線透過 SSH 在 Mini PC 上執行。每組的流程：

1. 開 App，每 5 秒產生一筆告警
2. 第 20 秒起斷線（場域上行用 `uplink.sh cut`，App 端用 `uplink.sh cut-app`；輪詢信箱另外讓 App 停止輪詢）
3. 恢復後再產生 30 秒的告警，然後等 90 秒讓晚到的通知進來
4. 關掉 App，用 ALARM 前後的序號算出這組產生了哪些告警，再跟 App 收到的比

```bash
python3 experiments/run_matrix.py --reps 1          # 跑一輪
python3 experiments/run_matrix.py --reps 5          # 完整矩陣；已經跑完的組會跳過，中斷後重跑就會接著做
python3 experiments/run_matrix.py --only discovery-uplink-300 --reps 1
```

實驗期間會先停掉 Mini PC 上背景的感測器，結束時開回來，也會確認斷線規則已經清掉。

每組一列寫進 `results/summary.csv`：產生、收到、漏掉、重複的筆數，補齊時間（斷線中產生的告警全部到齊、距離恢復的秒數；有漏就留空），以及斷線以外告警的延遲 p50、p95。原始紀錄在 `raw/<組名>/`，不進 git。

延遲是 Mac 的收到時間減掉 Mini PC 的產生時間，兩台都靠 NTP 校時。

## 原始紀錄的備份

原始紀錄不進 git，12/22 跑完後備份了一份到 Mini PC：

- 位置：Mini PC 的 `om2m` 帳號底下 `~/backups/raw-20261222.tar.gz`（約 1 MB，壓縮前約 4.7 MB）
- SHA-256：`c0d4f81862659b6dc10fae0d4636f219de4b47379980873ed6ad9c9eb346c5d4`
- 內容：
  - `experiments/raw/`：12/22 完整實驗的 105 組，每組一個資料夾，裡面有 `app.jsonl`（App 收到的每一筆告警與斷線、重連事件）、`app.out`（App 的畫面輸出）、`fault.json`（這組斷線和恢復的時間點）
  - `results/smoke/`：12/15 到 12/19 手動試跑的紀錄，`docs/PLAN.md` 的試跑結果表就是從這裡整理的
- 另外，每次斷線和恢復的完整紀錄一直寫在 Mini PC 的 `~/onem2m/results/faults.jsonl`，沒有放進備份檔

還原：在 repo 根目錄執行 `ssh mini-pc-om2m 'cat ~/backups/raw-20261222.tar.gz' | tar xzf -`。

## 額外流量（12/22 補量）

執行器加了 `--out`，App 結束時會記下這一側整段執行的流量：送出並收到回應的請求數和位元組，以及收到的通知數和位元組。位元組算的是 HTTP 的起始行、標頭和內容，不含 TCP/IP。斷線中沒有回應的請求不算。只量 App 這一側，MN-CSE 轉寫到 VPS 信箱那一段沒有量。

```bash
python3 experiments/run_matrix.py --reps 1 --out experiments/results/traffic.csv \
  --only direct-normal-0,mailbox-normal-0,discovery-normal-0,direct-uplink-300,mailbox-uplink-300,discovery-uplink-300
```

結果在 `results/traffic.csv`，每種只跑了 1 次，原始紀錄在 `raw/traffic/`（不進 git）。

| 做法 | 正常 140 秒（10 筆告警） | 場域上行斷 5 分鐘，共 440 秒（70 筆） |
|---|---|---|
| 直接通知 | 167 KB | 179 KB，漏 47 筆 |
| 輪詢信箱 | 681 KB | 1082 KB，漏 47 筆 |
| Discovery 補回 | 221 KB | 331 KB，漏 0 筆 |

怎麼讀這張表：

- 每種做法啟動時都會把 ALARM 和 MAILBOX 各列一次，當作「之前的不算漏接」的基準，一次約 52 KB，兩次約 105 KB。Discovery 補回啟動時還會再補一次，多 52 KB。扣掉這段，直接通知和 Discovery 補回平常的花費差不多，主要是每 2 秒一次的心跳，每次約 0.75 KB
- 輪詢信箱最貴：信箱每多一筆，App 就把整個信箱列一次（信箱存了 1000 筆，一次約 52 KB），所以每筆告警約多花 57 KB。這是目前的寫法造成的，改成只拿最新一筆就能省掉大半，但還沒改
- Discovery 補回斷 5 分鐘時比直接通知多約 150 KB：恢復時列一次 ALARM，再把漏掉的 47 筆一筆筆拿回來，另外有 12 筆跟通知重複
