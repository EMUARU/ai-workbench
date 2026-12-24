#!/usr/bin/env bash
# 加入 Tailscale（把核准連結推到手機），然後啟動 Gateway 與祕書、關掉公開的 SSH。可以重跑。
set -euo pipefail
umask 022  # OpenClaw 不載入誰都能改的外掛資料夾
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"

state() { tailscale status --json 2>/dev/null | jq -r '.BackendState // empty'; }

if [ "$(state)" != Running ]; then
  log "等主人核准這台主機加入 Tailscale"
  # --operator 每次都要寫：下面設過之後，重新登入時少寫任何一個現有設定，tailscale up 會拒絕執行
  tailscale up --hostname="${CLOUD_HOSTNAME:-aiw-cloud}" --advertise-tags=tag:aiw-cloud \
    --operator="$AIW_USER" 2>&1 |
    while IFS= read -r line; do
      if [[ $line =~ https://login\.tailscale\.com/a/[A-Za-z0-9]+ ]]; then
        until push "雲端主機等你核准" "點開，用平常的 Tailscale 帳號登入，按 Connect" "${BASH_REMATCH[0]}"; do
          log "推播失敗，1 分鐘後再試"
          sleep 60
        done
        log "核准連結已推到手機"
      else
        echo "$line"
      fi
    done
  [ "$(state)" = Running ] || { log "還沒加入"; exit 1; }
fi
tailscale set --operator="$AIW_USER"

# 能從 Tailscale 連進來之後，才關掉公開的 SSH
ufw --force delete limit 22/tcp >/dev/null
touch /var/lib/aiw-joined

name=$(tailscale status --json | jq -r '.Self.DNSName | rtrimstr(".")')
[[ $name =~ ^[a-z0-9.-]+$ ]] || { log "讀不到這台主機的網址"; exit 1; }
conf=$AIW_HOME/data/config/secretary.toml
as_user sed -i "s|^ntfy_click = .*|ntfy_click = \"https://$name/\"|" "$conf"

log "Gateway"
as_user openclaw gateway install --force --runtime-path /opt/node/bin/node >/dev/null
for _ in $(seq 60); do
  curl -fsS -m 5 http://127.0.0.1:18789/readyz >/dev/null 2>&1 && ready=1 && break
  sleep 5
done
[ -n "${ready:-}" ] || { log "Gateway 5 分鐘內沒有就緒"; exit 1; }

log "祕書"
workspace=$AIW_HOME/.openclaw/workspace
as_user test ! -e "$workspace/AGENTS.md" -o -f "$workspace/AGENTS.md" || { log "AGENTS.md 不是一般檔案"; exit 1; }
as_user grep -q 'aiw-cloud-rules' "$workspace/AGENTS.md" ||
  as_user tee -a "$workspace/AGENTS.md" <"$here/cloud-rules.md" >/dev/null
as_user secretary orders --write "$workspace/AGENTS.md"
as_user secretary jobs
as_user systemctl --user enable aiw-secretary.service aiw-health.timer aiw-backup.timer
as_user systemctl --user restart aiw-secretary.service aiw-health.timer aiw-backup.timer

[ -e /var/lib/aiw-announced ] || {
  push "雲端主機好了" "點開後到 Settings → Models 連接 ChatGPT。這裡只談非私密的事" "https://$name/"
  touch /var/lib/aiw-announced
}
log "完成：https://$name/"
