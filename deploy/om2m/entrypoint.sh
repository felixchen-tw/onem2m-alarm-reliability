#!/bin/sh
# 依環境變數產生 config.ini 後啟動 OM2M。拒絕用預設帳密或弱密碼啟動。
set -eu

ROLE="${OM2M_ROLE:?OM2M_ROLE 要設成 in 或 mn}"
[ -d "/opt/om2m-dist/$ROLE" ] || { echo "OM2M_ROLE 只能是 in 或 mn" >&2; exit 1; }

check_cred() { # 名稱 值
  case "$2" in
    admin:admin|guest:guest|"") echo "$1 不能是預設值或空白" >&2; exit 1 ;;
  esac
  echo "$2" | grep -Eq '^[A-Za-z0-9._-]+:[A-Za-z0-9._-]{16,}$' \
    || { echo "$1 格式要是 帳號:密碼，密碼至少 16 字、只用英數與 ._-" >&2; exit 1; }
}
check_cred OM2M_ADMIN "${OM2M_ADMIN:-}"
check_cred OM2M_GUEST "${OM2M_GUEST:-}"

# 程式檔每次啟動都換成映像裡的版本，database/ 是 volume，不會被蓋掉
mkdir -p /om2m
cp -r "/opt/om2m-dist/$ROLE/." /om2m/
CFG=/om2m/configuration/config.ini

set_prop() { # key value：刪掉舊的那行再加上新的
  sed -i "/^$1=/d" "$CFG"
  printf '%s=%s\n' "$1" "$2" >> "$CFG"
}
set_prop org.eclipse.om2m.adminRequestingEntity "$OM2M_ADMIN"
set_prop org.eclipse.om2m.guestRequestingEntity "$OM2M_GUEST"
# 別台 CSE 用來連回這台的位址（寫進 poa）
[ -n "${CSE_BASE_ADDRESS:-}" ] && set_prop org.eclipse.om2m.cseBaseAddress "$CSE_BASE_ADDRESS"
if [ "$ROLE" = mn ]; then
  set_prop org.eclipse.om2m.remoteCseAddress "${REMOTE_CSE_ADDRESS:?MN-CSE 要設 REMOTE_CSE_ADDRESS}"
  set_prop org.eclipse.om2m.remoteCsePort "${REMOTE_CSE_PORT:-8080}"
fi

cd /om2m
exec ./start.sh
