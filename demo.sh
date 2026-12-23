#!/bin/bash
# Demo 用的短指令，在 Mac 上跑。完整流程見 docs/DEMO.md。
#
#   ./demo.sh phone             把手機畫面投到 Mac（手機要用 USB 線接著）
#   ./demo.sh check             Demo 前檢查：手機、兩台 CSE、斷線規則
#   ./demo.sh alarms [分鐘]     每 5 秒產生一筆告警，預設 15 分鐘，Ctrl+C 提早停
#   ./demo.sh cut [秒]          場域上行斷線，預設 150 秒後自動恢復
#   ./demo.sh restore           立刻清掉斷線規則
set -euo pipefail
cd "$(dirname "$0")"
MINI=mini-pc-om2m
METER=AE-PowerMeter-F2-01

case "${1:-}" in
  phone)
    exec scrcpy --stay-awake --window-title "手機（S24）" --max-size 1600 ;;
  check)
    adb devices | grep -qw device$ && echo "✓ 手機" || echo "✗ 手機：adb 看不到，換線或把 USB 模式改成傳輸檔案"
    set -a; . ./.env; set +a
    for u in "$MN_URL" "$IN_URL"; do
      code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$u/webpage/" || true)
      [ "$code" = 302 ] && echo "✓ $u" || echo "✗ $u 連不到（$code），確認 Tailscale"
    done
    ssh "$MINI" 'cd ~/onem2m && fault-injection/uplink.sh status' ;;
  alarms)
    n=$(( ${2:-15} * 60 / 5 ))
    # -t 讓 Ctrl+C 傳到 Mini PC，產生告警的容器會跟著停
    ssh -t "$MINI" "cd ~/onem2m/deploy/mn-cse && docker compose run --rm sensors python -B /ae/sensors.py --only $METER --interval 5 --over-prob 1 --count $n" ;;
  cut)
    ssh "$MINI" "cd ~/onem2m && fault-injection/uplink.sh cut ${2:-150}" ;;
  restore)
    ssh "$MINI" 'cd ~/onem2m && fault-injection/uplink.sh restore && fault-injection/uplink.sh status' ;;
  *)
    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
