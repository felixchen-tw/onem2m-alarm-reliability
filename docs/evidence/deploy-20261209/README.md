# 部署後檢查（12/09）

IN-CSE 跑在 VPS（rootful Docker，部署帳號 om2m，不用 root），MN-CSE 跑在 Mini PC（om2m 帳號的 rootless Docker，碰不到同一台的其他服務）。兩台之間走 Tailscale，兩個 CSE 的埠都只綁在 Tailscale IP 上，公網連不到。

用 `deploy/verify_deploy.py` 在 Mini PC 上跑，接收器也開在 Mini PC，結果在 `verify.json`，全部通過：

- `admin:admin`、`guest:guest` 打兩台 CSE 都回 4103，新帳密可以用
- MN-CSE 已註冊到 IN-CSE
- IN 上掛了 `/mn-cse`、acop 16 的 ACP 之後，MN 的通知送得到，`X-M2M-Origin` 是 `/mn-cse`；沒掛 ACP 的對照組收到 0 則
- 訂閱的 `nu` 寫成資源路徑時，OM2M 改用管理者帳密送通知，沒掛 ACP 也送得到。所以 `nu` 一律寫成網址

帳密只在兩台主機的 `.env`（權限 600），IP 位址不放進 repo。
