# deploy：部署設定

| 目錄 | 機器 | 內容 |
|---|---|---|
| `in-cse/` | 台灣 VPS | OM2M IN-CSE 的 docker compose（已完成）；反向代理（TLS，只開 443）（待補）；IN 和 MN 之間走 Tailscale |
| `mn-cse/` | Debian 13 Mini PC | OM2M MN-CSE 的 docker compose，註冊到 VPS 的 IN-CSE（已完成） |
| `om2m/` | 兩台都用 | 專案版 OM2M 的 patch、Dockerfile（在容器裡套 patch 編譯，IN、MN 共用一個映像）、啟動腳本（拒絕預設帳密） |
| `verify_deploy.py` | 部署後 | 檢查預設帳密被拒、MN 已註冊、ACP 放行通知、通知不帶管理者帳密 |

原則：密碼與金鑰只放 `.env` 或各機器的 `/etc/wireguard/`，不進 git；OM2M 預設的 `admin:admin`、`guest:guest` 部署前一定要改，改完用新資料庫初始化（見 [om2m/README.md](om2m/README.md)）。

## 主機帳號

兩台都用專門的 `om2m` 帳號部署，不用 root。VPS 上 om2m 在 docker 群組；Mini PC 上還跑著其他服務，所以 MN-CSE 用 om2m 的 rootless Docker，碰不到其他容器。

## 啟動

每台機器在對應目錄放 `.env`（照 `.env.example` 填），然後：

```bash
docker compose up -d --build
```

兩台的 `OM2M_CSE_ADMIN` 要設成同一組：OM2M 1.4.1 的 MN-CSE 註冊到 IN-CSE 時，用的是自己的管理者帳密，IN-CSE 要認得。MN-CSE 註冊和 CSE 之間的通知都寫死走 `http://`，所以 IN 和 MN 之間一定要走 Tailscale（底層是 WireGuard，VPS 叫 `tw-vps`、Mini PC 叫 `felix-server`），不能直接開在公網上。

MN-CSE 訂閱的 `nu` 要寫成網址（`http://<VPS 的 Tailscale IP>:8080/~/in-cse/in-name/<AE>`），不要寫資源路徑（`/in-cse/in-name/<AE>`）。寫資源路徑時，OM2M 會把通知的發送者換成管理者帳密，IN 上的 ACP 也就擋不住（12/09 在 Mini PC 上本地實測，見 `docs/evidence/deploy-local-20261209/`）。
