#!/bin/bash
# 場域上行斷線與網路劣化，在 Mini PC 上用 om2m 帳號跑，不需要 root。
#
#   uplink.sh cut [秒數]          斷線；有給秒數就自動恢復
#   uplink.sh cut-app [秒數]      App 端斷線：只丟掉 MN-CSE 和 App 之間的封包，MN 到 IN 照常
#   uplink.sh netem <參數…>       劣化 MN-CSE 往外的連線（App 連進來的不受影響），例如：uplink.sh netem delay 100ms loss 5%
#   uplink.sh restore             恢復（兩種都清掉，可以重複執行）
#   uplink.sh status
#
# 規則只加在 om2m 的 rootless Docker 自己的網路命名空間裡，主機的網路、SSH 和其他服務都碰不到。
# 擋的是 MN-CSE 對外的連線：送往 IN-CSE（8080）、App（9090～9099，同一台可以開好幾個 App），以及外面連進 MN-CSE（8282）。
# 場域內的感測器、告警規則走容器之間的網路，斷線時照常產生告警。
set -euo pipefail
cd "$(dirname "$0")"
LOG="${FAULT_LOG:-../results/faults.jsonl}"
CHAIN=UPLINK_CUT
export PATH="$PATH:/usr/sbin:/sbin"

ns() { nsenter -U --preserve-credentials -n -m -t "$(cat "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/dockerd-rootless/child_pid")" "$@"; }
note() { mkdir -p "$(dirname "$LOG")"; echo "{\"t\": $(date +%s.%N), \"event\": \"$1\", \"args\": \"${2:-}\"}" | tee -a "$LOG"; }

restore() {
  # 規則不在時 -D 會失敗，那就是已經恢復了
  while ns iptables -D DOCKER-USER -j $CHAIN 2>/dev/null; do :; done
  while ns iptables -D OUTPUT -j $CHAIN 2>/dev/null; do :; done
  ns iptables -F $CHAIN 2>/dev/null || true
  ns iptables -X $CHAIN 2>/dev/null || true
  ns tc qdisc del dev tap0 root 2>/dev/null || true
  if ns iptables -S | grep -q $CHAIN; then echo "恢復失敗，規則還在" >&2; exit 1; fi
}

case "${1:-}" in
  cut|cut-app)
    ports=8080,9090:9099; [ "$1" = cut-app ] && ports=9090:9099
    [[ "${2:-1}" =~ ^[0-9]+$ ]] || { echo "秒數要是整數" >&2; exit 1; }
    restore
    ns iptables -N $CHAIN
    ns iptables -A $CHAIN -o tap0 -p tcp -m multiport --dports $ports -j DROP
    ns iptables -A $CHAIN -p tcp --dport 8282 -j DROP
    ns iptables -I DOCKER-USER -j $CHAIN
    ns iptables -I OUTPUT -j $CHAIN
    note "$1" "${2:-}"
    if [ -n "${2:-}" ]; then
      trap 'restore; note restore' EXIT
      trap 'exit 130' INT TERM HUP
      sleep "$2"
    fi ;;
  netem)
    shift
    [ $# -gt 0 ] || { echo "要給 netem 參數，例如 delay 100ms loss 5%" >&2; exit 1; }
    restore
    ns tc qdisc add dev tap0 root netem "$@"
    note netem "$*" ;;
  restore) restore; note restore ;;
  status) ns iptables -S | grep $CHAIN || echo "沒有斷線規則"; ns tc qdisc show dev tap0 ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
