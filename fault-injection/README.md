# fault-injection：斷線與網路劣化腳本

| 斷線類型 | 做法 |
|---|---|
| App 端斷線 | 實驗時用 `uplink.sh cut-app [秒數]`，丟掉 MN-CSE 和 App 之間的封包（App 的埠 9090～9099）；輪詢信箱再加 `ae/alarm_app.py --offline 開始:長度`，停止向 VPS 輪詢。真機驗證時手機切飛航模式 |
| 場域上行斷線 | `uplink.sh cut [秒數]`：擋掉 MN-CSE 和 IN-CSE、App 之間的連線 |
| 網路劣化 | `uplink.sh netem delay 100ms loss 5%`：加延遲與掉包 |

`uplink.sh` 在 Mini PC 上用 `om2m` 帳號跑，不需要 root。規則只加在 rootless Docker 自己的網路裡，所以 SSH 和同一台的其他服務都不受影響。斷線時，感測器和告警規則照常運作，告警會繼續寫進 MN-CSE。

`netem` 只影響 MN-CSE 往外送的通知；App 連進 MN-CSE 做 Discovery 的流量不經過那個介面，不會變慢。

`uplink.sh restore` 恢復，`uplink.sh status` 看目前狀態。每次斷線和恢復的時間記在 `results/faults.jsonl`，給分析用。
