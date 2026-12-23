# Demo 流程

整段大約 12 分鐘。手機畫面用 scrcpy 投到 Mac，台下看得到兩個 App 並排：左邊是直接通知，右邊是 Discovery 補回。斷線演兩次，一次是手機開飛航模式（App 端斷線），一次是從 Mac 擋掉 Mini PC 的上行（場域上行斷線）。

## 事前準備（Demo 前 10 分鐘）

### Mac

1. 手機用 USB-C 線直接插 Mac 本體，不要經過 Hub。手機的 USB 偵錯要開著
2. 開手機畫面：

   ```bash
   scrcpy --stay-awake --window-title "手機（S24）" --max-size 1600
   ```

3. 開一個終端機，連到 Mini PC：`ssh mini-pc-om2m`，先確認沒有殘留的斷線規則：

   ```bash
   cd ~/onem2m && fault-injection/uplink.sh status
   ```

   要看到「沒有斷線規則」。
4. 瀏覽器開 OM2M 的網頁介面（MN-CSE 是 Mini PC 的 `:8282/webpage`，IN-CSE 是 VPS 的 `:8080/webpage`，位址用 Tailscale 的），用管理者帳密登入，停在 `AE-AlarmRule/ALARM`
5. 視窗排版：左半邊手機畫面，右上終端機，右下瀏覽器

### 手機

1. 關掉 Wi-Fi，只用行動數據；確認 Tailscale 開著
2. 打開 Termux，先執行 `termux-wake-lock`，避免手機進入省電模式
3. 開兩個 Termux 視窗（左緣往右滑 → New session），分割畫面左右並排
4. 左邊視窗，直接通知：

   ```bash
   cd ~/onem2m && rm -f results/demo-direct.jsonl && python ae/alarm_app.py --mode direct --name demo-direct --port 9091 --log results/demo-direct.jsonl
   ```

5. 右邊視窗，Discovery 補回：

   ```bash
   cd ~/onem2m && rm -f results/demo-disc.jsonl && python ae/alarm_app.py --mode discovery --name demo-disc --port 9092 --log results/demo-disc.jsonl
   ```

   兩邊都出現「App 啟動」才往下走。`rm -f` 是把上一次的紀錄清掉，讓缺號從這次開始算。

## 正式流程

### 1. 介紹架構（約 2 分鐘）

邊講邊指 OM2M 網頁介面：感測器 AE 把讀數寫進 MN-CSE，告警規則 AE 看到超過 5000 W 就寫一筆告警到 `ALARM`，兩個 App 都訂閱了 `ALARM`。

### 2. 正常情況（約 1 分鐘）

在 Mac 的終端機讓電表每 5 秒產生一筆超標讀數，跑 15 分鐘：

```bash
cd ~/onem2m/deploy/mn-cse && docker compose run --rm -T sensors python -B /ae/sensors.py --only AE-PowerMeter-F2-01 --interval 5 --over-prob 1 --count 180
```

這個指令會佔住終端機，斷線指令要另開一個 `ssh mini-pc-om2m` 的分頁來下。

要講的：兩邊每 5 秒都收到一筆，序號連續，「缺」那欄是「無」。

### 3. App 端斷線：手機開飛航模式（約 3 分鐘）

1. 手機開飛航模式，**至少 2 分鐘**。1 分鐘以內，直接通知靠 TCP 重試，通常只會晚到，看不出漏接
2. 等的時候講：OM2M 1.4.1 送不到通知就丟掉，不會補送，規格裡的 `pendingNotification` 跟 `pollingChannel` 它都沒做
3. 關掉飛航模式，等 Tailscale 重新連上（大約 10 秒）

要講的：左邊直接通知的「缺」會列出一整段序號；右邊 Discovery 補回幾秒內就補齊，「缺」回到「無」，畫面會寫補回幾筆。

### 4. 場域上行斷線：擋掉 Mini PC 的對外連線（約 3 分鐘）

在另一個終端機分頁：

```bash
cd ~/onem2m && fault-injection/uplink.sh cut 150
```

這會擋掉 Mini PC 對外送出的通知和外面連進 MN-CSE 的連線，150 秒後自動恢復，只擋這幾個埠，SSH 不受影響。等的時候講：這模擬場域的家用寬頻斷掉，告警還是照樣產生，只是送不出去。

要講的：恢復後，左邊又多一段缺號；右邊照樣補齊。

### 5. 實驗數據（約 2 分鐘）

切到簡報上的數據表：5 輪 105 組，斷 5 分鐘時直接通知漏 46～47 筆（共 70 筆），輪詢信箱撐得過 App 端斷線、撐不過場域上行斷線，Discovery 補回兩種都 0 漏。數據在 `experiments/results/summary.csv`，流量在 `experiments/results/traffic.csv`。

## 收尾

1. 手機兩個 Termux 視窗按 Ctrl+C 結束 App，App 會自己刪掉訂閱
2. Mac 的終端機：產生告警的指令按 Ctrl+C；再確認一次斷線規則已經清掉

   ```bash
   cd ~/onem2m && fault-injection/uplink.sh restore && fault-injection/uplink.sh status
   ```

## 出狀況時

| 狀況 | 怎麼辦 |
|---|---|
| scrcpy 視窗沒出現 | `adb devices` 要看到手機；看不到就換線，或手機通知列把 USB 模式改成「傳輸檔案」 |
| App 啟動時說建立訂閱失敗 | 手機的 Tailscale 沒開，或 MN-CSE 連不回手機；開 Tailscale 後重跑 |
| 關掉飛航模式後右邊一直沒補 | Tailscale 還沒連上，再等 10 秒；還是不行就到 Tailscale App 手動連線 |
| 斷線之後收不到任何告警 | `uplink.sh status` 看是不是規則沒清掉，用 `uplink.sh restore` 清掉 |
| 現場網路完全不能用 | 播預錄的備援影片 |
