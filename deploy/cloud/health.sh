#!/usr/bin/env bash
# 每 5 分鐘由 aiw 的 systemd 跑一次。死掉的服務 systemd 會自己重啟；這裡抓「還活著但卡住」、
# 磁碟快滿、和重啟也救不回來的情況。同一個問題 6 小時內只推播一次，恢復後再說一聲。
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"
dir=${AIW_STATE:-$AIW_HOME/data/health}
mkdir -p "$dir"

# report 名稱 好的嗎(0/1) 說明
report() {
  local mark=$dir/$1.told
  if [ "$2" = 0 ]; then
    [ ! -e "$mark" ] || { push "雲端主機恢復了" "$3" && rm -f "$mark"; }
  elif [ -z "$(find "$mark" -mmin -360 2>/dev/null)" ]; then
    push "雲端主機有問題" "$3" && touch "$mark"
  fi
}

if curl -fsS -m 20 http://127.0.0.1:18789/readyz >/dev/null 2>&1; then
  rm -f "$dir/bad"
  report gateway 0 "Gateway 又能用了"
else
  echo x >>"$dir/bad"
  n=$(wc -l <"$dir/bad")
  # 連續第 2 次才重啟（剛開機、剛更新不算）；之後每小時最多再試一次
  [ $((n % 12)) = 2 ] && systemctl --user restart openclaw-gateway.service
  [ "$n" -ge 4 ] && report gateway 1 "Gateway 重啟後還是不能用。跟 Claude 說「修雲端主機」"
fi

systemctl --user is-active --quiet aiw-secretary.service
report secretary $? "祕書背景程序的狀態變了。沒恢復的話，跟 Claude 說「修雲端主機」"

free=$(df --output=avail -BG "$AIW_HOME" | tail -1 | tr -dc 0-9)
[ "$free" -ge 3 ]
report disk $? "磁碟剩 ${free} GB"
exit 0
