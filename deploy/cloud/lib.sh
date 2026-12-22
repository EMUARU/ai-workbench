# shellcheck shell=bash
# 共用設定與函式。install.sh、join.sh、health.sh 都會讀。
AIW_USER=aiw
AIW_HOME=/home/$AIW_USER
AIW_REPO=${AIW_REPO:-/opt/ai-workbench}
AIW_ENV=/etc/ai-workbench/cloud.env
export PATH=/opt/node/bin:/opt/openclaw/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

# shellcheck disable=SC1090
[ -r "$AIW_ENV" ] && . "$AIW_ENV"
NTFY_SERVER=${NTFY_SERVER:-https://ntfy.sh}

log() { echo "[aiw] $*"; }

# push 標題 內文 [點了打開的網址]：推到手機。失敗回傳非 0，不中斷呼叫的人。
push() {
  local body
  body=$(jq -n --arg topic "$NTFY_TOPIC" --arg title "$1" --arg message "$2" --arg click "${3:-}" \
    '{topic: $topic, title: $title, message: $message}
     + (if $click == "" then {} else {click: $click} end)') || return 1
  curl -fsS -m 20 -H 'Content-Type: application/json' -d "$body" "$NTFY_SERVER" >/dev/null
}

# as_user 指令...：用 aiw 的身分跑，並連得到它的 systemd（systemctl --user）。
as_user() {
  local dir
  dir=/run/user/$(id -u "$AIW_USER")
  runuser -u "$AIW_USER" -- env -C "$AIW_HOME" HOME="$AIW_HOME" PATH="$PATH" \
    XDG_RUNTIME_DIR="$dir" DBUS_SESSION_BUS_ADDRESS="unix:path=$dir/bus" "$@"
}

# put 路徑：把標準輸入寫成 aiw 的檔案（只有 aiw 讀得到）。由 aiw 自己寫，root 不碰它的資料夾。
put() {
  # shellcheck disable=SC2016
  as_user sh -c 'umask 077; cat >"$1"' put "$1"
}

# quiet 指令...：成功就不出聲，失敗才把它說的話印出來。
quiet() {
  local out
  out=$("$@" 2>&1) || { echo "$out" | tail -n 30 >&2; return 1; }
}

# apt_get 參數...：剛開機時系統自己也在用 apt，等它；鏡像站偶爾失敗也重試。
apt_get() {
  local i
  for i in 1 2 3 4 5; do
    DEBIAN_FRONTEND=noninteractive quiet apt-get -qq -o DPkg::Lock::Timeout=600 "$@" && return
    log "apt-get $1 失敗（第 $i 次），30 秒後再試"
    sleep 30
  done
  return 1
}

install_tailscale() {
  local url=https://pkgs.tailscale.com/stable/ubuntu/noble
  curl -fsSL "$url.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg &&
    curl -fsSL "$url.tailscale-keyring.list" -o /etc/apt/sources.list.d/tailscale.list &&
    apt_get update && apt_get install -y tailscale
}
