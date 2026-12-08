# deploy：部署設定

| 目錄 | 機器 | 內容（待補） |
|---|---|---|
| `in-cse/` | 台灣 VPS | OM2M IN-CSE 的 docker compose、反向代理（TLS，只開 443）、WireGuard 中樞設定範本 |
| `mn-cse/` | Debian 13 Mini PC | OM2M MN-CSE 的 docker compose，註冊到 VPS 的 IN-CSE |

原則：密碼與金鑰只放 `.env` 或各機器的 `/etc/wireguard/`，不進 git；OM2M 預設的 `admin:admin` 部署前一定要改。
