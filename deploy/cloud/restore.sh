#!/usr/bin/env bash
# 從 backup.sh 做的一包還原到這台主機（要先跑過 install.sh）。用 root 跑：
#   restore.sh /home/aiw/backups/aiw-20270115-040000
# 現在的內容搬到 /home/aiw/before-restore-<時間>，不刪除。
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"
[ "$(id -u)" = 0 ] || { echo "要用 root 跑" >&2; exit 1; }
[ -d "${1:-}" ] || { echo "用法：restore.sh <備份資料夾>" >&2; exit 1; }
from=$(realpath "$1")
stamp=$(date +%Y%m%d-%H%M%S)

(cd "$from" && sha256sum -c --quiet SHA256SUMS)
work=$(as_user mktemp -d "$AIW_HOME/restore-XXXXXX")
trap 'rm -rf "$work"' EXIT
for f in openclaw.tar.gz data.tar.gz; do put "$work/$f" <"$from/$f"; done

# 先在旁邊全部展開、檢查過，才動現在的資料
# 用空的設定跑：現在的設定可能就是壞掉的那個
quiet as_user env OPENCLAW_STATE_DIR="$work/none" OPENCLAW_CONFIG_PATH="$work/none/openclaw.json" \
  openclaw backup restore "$work/openclaw.tar.gz" --target "$work/openclaw" --json
as_user tar -C "$work" -xzf "$work/data.tar.gz"
state=$(as_user find "$work/openclaw" -type d -path '*/payload/posix/home/aiw/.openclaw' -prune)
[ -f "$state/openclaw.json" ] || { echo "備份裡找不到 OpenClaw 的資料，什麼都沒改" >&2; exit 1; }
lines=$work/data/secretary/work-export.jsonl
[ ! -e "$lines" ] || as_user /opt/aiw-venv/bin/python -m ai_workbench.secretary \
  --config "$work/data/config/secretary.toml" backup --restore "$lines" "$work/data/secretary/work.sqlite3"

as_user systemctl --user stop aiw-health.timer aiw-secretary.service openclaw-gateway.service || true
old=$AIW_HOME/before-restore-$stamp
as_user mkdir "$old"
for d in .openclaw data; do
  [ ! -e "$AIW_HOME/$d" ] || as_user mv "$AIW_HOME/$d" "$old/$d"
done
as_user mv "$state" "$AIW_HOME/.openclaw"
as_user mv "$work/data" "$AIW_HOME/data"
quiet as_user openclaw doctor --non-interactive || log "openclaw doctor 有話要說，請看 openclaw doctor"
log "資料已換回備份的內容，重新啟動服務（舊的在 $old）"
systemctl restart aiw-join.service
