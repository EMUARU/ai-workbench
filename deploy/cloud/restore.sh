#!/usr/bin/env bash
# 從 backup.sh 做的一包還原到這台主機（要先跑過 install.sh）。用 root 跑，備份要放在 aiw 讀得到的地方：
#   restore.sh /home/aiw/aiw-20270115-040000
# 現在的內容搬到 /home/aiw/before-restore-<時間>，不刪除。中途失敗會換回原樣。
#
# 備份和 aiw 的資料夾 aiw 都改得到，所以 root 不直接讀寫裡面的檔案，全部用 aiw 的身分做。
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"
[ "$(id -u)" = 0 ] || { echo "要用 root 跑" >&2; exit 1; }
[ -n "${1:-}" ] || { echo "用法：restore.sh <備份資料夾>" >&2; exit 1; }
from=$(realpath -ms "$1")
old=$AIW_HOME/before-restore-$(date +%Y%m%d-%H%M%S)
units=(aiw-health.timer aiw-backup.timer aiw-health.service aiw-backup.service
  aiw-secretary.service openclaw-gateway.service)
swapping=
stopped=
work=

die() { echo "$1，什麼都沒改" >&2; exit 1; }

# 展開好的那份在哪裡
staged() { if [ "$1" = data ]; then echo "$work/data"; else echo "$state"; fi; }

there() { as_user test -e "$1"; }

put_back() {
  local d new
  for d in .openclaw data; do
    new=$(staged "$d")
    if ! there "$new"; then as_user mv "$AIW_HOME/$d" "$new" || return; fi  # 不在暫存區，表示已經換上去了
    if there "$old/$d"; then as_user mv "$old/$d" "$AIW_HOME/$d" || return; fi
  done
}

# 還沒換完就停下來：把舊的搬回原位，服務照舊啟動
finish() {
  local code=$?
  trap - EXIT
  trap '' HUP INT TERM PIPE  # 終端機斷了之後連印字都會失敗，收尾一定要做完
  set +e
  if [ -n "$swapping" ]; then
    log "還原沒有做完，換回原本的資料"
    put_back || {
      log "換不回去。原本的資料在 $old，備份展開在 $work，都沒有刪；服務先停著，要人處理"
      exit 1
    }
    as_user rmdir "$old" || true
  fi
  # 換好之後才被打斷（例如 SSH 斷線）也一樣：服務停過就要再啟動
  [ -z "$stopped" ] || systemctl restart --no-block aiw-join.service
  [ -z "$work" ] || as_user rm -rf "$work"
  exit "$code"
}
trap finish EXIT
trap 'exit 1' INT TERM HUP

work=$(as_user mktemp -d "$AIW_HOME/restore-XXXXXX")
for f in openclaw.tar.gz data.tar.gz SHA256SUMS; do
  as_user test -f "$from/$f" && as_user cp -- "$from/$f" "$work/$f" || die "aiw 讀不到 $from/$f"
done
# 核對的是複製過來的這份，之後也只用這份
for f in openclaw.tar.gz data.tar.gz; do
  want=$(as_user awk -v f="$f" '$2 == f {print $1}' "$work/SHA256SUMS")
  got=$(as_user sha256sum "$work/$f")
  [[ $want =~ ^[0-9a-f]{64}$ && ${got%% *} = "$want" ]] || die "$f 和雜湊清單對不上"
done

# 先在旁邊全部展開、檢查過，才動現在的資料
# 用空的設定跑：現在的設定可能就是壞掉的那個
quiet as_user env OPENCLAW_STATE_DIR="$work/none" OPENCLAW_CONFIG_PATH="$work/none/openclaw.json" \
  openclaw backup restore "$work/openclaw.tar.gz" --target "$work/openclaw" --json ||
  die "OpenClaw 的備份解不開"
as_user tar -C "$work" -xzf "$work/data.tar.gz" data || die "data.tar.gz 解不開"
state=$(as_user find "$work/openclaw" -type d -path '*/payload/posix/home/aiw/.openclaw' -prune)
as_user test -f "$state/openclaw.json" || die "備份裡找不到 OpenClaw 的資料"
# 祕書的資料裡不該有連結；有的話換上去之後可能指回自己或指到別處
links=$(as_user find "$work/data" -type l) && [ -z "$links" ] || die "祕書的資料裡有連結"
as_user test -f "$work/data/config/secretary.toml" || die "備份裡找不到祕書的資料"
lines=$work/data/secretary/work-export.jsonl
! there "$lines" || quiet as_user /opt/aiw-venv/bin/python -m ai_workbench.secretary \
  --config "$work/data/config/secretary.toml" backup --restore "$lines" "$work/data/secretary/work.sqlite3" ||
  die "工作紀錄還原不了"

as_user mkdir "$old" || die "建不了 $old"
swapping=1  # 從這裡開始，中途停下來都由 finish 換回去、重新啟動服務
stopped=1
systemctl stop aiw-join.service
as_user systemctl --user stop "${units[@]}" 2>/dev/null || true  # 新主機上可能還沒有這些服務
for unit in "${units[@]}"; do
  ! as_user systemctl --user is-active --quiet "$unit" || die "$unit 停不下來"
done
for d in .openclaw data; do
  ! there "$AIW_HOME/$d" || as_user mv "$AIW_HOME/$d" "$old/$d"
  as_user mv "$(staged "$d")" "$AIW_HOME/$d"
done
swapping=

log "資料已換回備份的內容，重新啟動服務（舊的在 $old）"
log "換掉的和還原的紀錄不一樣的地方。先核對再叫它繼續，免得同一件事做兩次："
as_user /opt/aiw-venv/bin/python "$here/compare_records.py" "$old/data" "$AIW_HOME/data" ||
  log "舊的紀錄讀不出來，請對照手機推播和聊天"
quiet as_user openclaw doctor --non-interactive || log "openclaw doctor 有話要說，請看 openclaw doctor"
systemctl restart aiw-join.service
stopped=
