# deploy：部署設定

| 目錄 | 機器 | 內容（待補） |
|---|---|---|
| `in-cse/` | 台灣 VPS | OM2M IN-CSE 的 docker compose、反向代理（TLS，只開 443）、WireGuard 中樞設定範本 |
| `mn-cse/` | Debian 13 Mini PC | OM2M MN-CSE 的 docker compose，註冊到 VPS 的 IN-CSE |
| `om2m/` | 兩台都用 | 專案版 OM2M 的 patch（連續失敗不刪訂閱）與編譯說明（已完成） |

原則：密碼與金鑰只放 `.env` 或各機器的 `/etc/wireguard/`，不進 git；OM2M 預設的 `admin:admin`、`guest:guest` 部署前一定要改，改完用新資料庫初始化（見 [om2m/README.md](om2m/README.md)）。
