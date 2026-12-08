# ae：各個 AE 程式

| AE | 跑在哪 | 做什麼（待補） |
|---|---|---|
| 感測器模擬 | Mini PC | 兩層樓電表、溫溼度，定時寫入 contentInstance |
| 告警規則 | Mini PC | 訂閱電表資料，超過門檻就寫入 `ALARM` container（附序號與產生時間） |
| 告警 App | Android（Termux） | 依做法接收告警：直接通知、輪詢、Discovery 補回；以 resourceID 去重並記錄收到時間 |

共用的 oneM2M 客戶端會從 `tests/om2m_behavior/om2m.py` 移到這裡。
