#!/usr/bin/env bash
# 每天做一包備份：OpenClaw（對話、記憶、設定、登入）加祕書的紀錄，當場驗證，留 3 天。
# 用 aiw 的身分跑。裡面有登入資料：只能存在這台主機和主人的筆電，不進任何 repo。
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"
dest=${1:-$AIW_HOME/backups}
mkdir -p "$dest"
name=aiw-$(date +%Y%m%d-%H%M%S)
part=$dest/.part-$name
trap 'rm -rf "$part"' EXIT
mkdir "$part"

secretary backup  # 工作紀錄的一致副本；正在寫入的 work.sqlite3 本身不進備份
quiet openclaw backup create --verify --output "$part/openclaw.tar.gz" --json
# 打包時剛好有檔案在寫，tar 會回傳 1，那份可能不完整：過幾秒重做，連續 3 次才算失敗
for try in 1 2 3; do
  tar -C "$AIW_HOME" --exclude='work.sqlite3*' --exclude='*.lock' --exclude='secretary-state/watch*' \
    -czf "$part/data.tar.gz" data && break
  [ "$try" -lt 3 ] || exit 1
  sleep 5
done
(cd "$part" && sha256sum openclaw.tar.gz data.tar.gz >SHA256SUMS)
mv "$part" "$dest/$name"
find "$dest" -maxdepth 1 -name 'aiw-2*' | sort | head -n -3 | xargs -r rm -rf
log "備份好了：$dest/$name"
