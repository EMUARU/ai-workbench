#!/usr/bin/env bash
# shellcheck disable=SC2016  # 單引號裡的 $ 要在容器裡展開
# 在一個有 systemd 的 Ubuntu 24.04 容器裡，跑真的 install.sh 和 join.sh（真的 Node、OpenClaw、
# ufw、sshd、祕書），記憶體限制 2 GB。Tailscale 和 ntfy 用假的，不登入任何帳號、不呼叫模型。
#   scripts/e2e_cloud_host.sh            需要 docker；約 3–5 分鐘
# 環境變數：E2E_PROXY、E2E_CA（要經過代理才能上網時），KEEP=1（結束後留著容器）
set -euo pipefail
trap 'echo "停在第 $LINENO 行" >&2' ERR
root=$(cd "$(dirname "$0")/.." && pwd)
box=aiw-cloud-e2e
topic=e2e-topic-0123456789abcdefghij

docker build -q -t $box - >/dev/null <<'D'
FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv dbus-user-session \
  ca-certificates python3 iproute2 >/dev/null && systemctl mask systemd-resolved
CMD ["/sbin/init"]
D
docker rm -f $box >/dev/null 2>&1 || true
[ -n "${KEEP:-}" ] || trap 'docker rm -f $box >/dev/null' EXIT
# 不用 --privileged：那樣容器裡的 systemd 會改到這台機器的時鐘（2026-12-22 發生過）
docker run -d --name $box --cap-add SYS_ADMIN --cap-add NET_ADMIN --security-opt seccomp=unconfined \
  --security-opt apparmor=unconfined --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup \
  --tmpfs /run --tmpfs /run/lock --memory 2g --memory-swap 4g --cpus 1 --shm-size 64m $box >/dev/null
in_box() { docker exec "$box" bash -c "$1"; }
ok() { echo "ok   $1"; }
must() { if in_box "$2" >/dev/null 2>&1; then ok "$1"; else echo "FAIL $1"; in_box 'journalctl -u aiw-join -n 30 --no-pager' || true; exit 1; fi; }

in_box 'for i in $(seq 60); do systemctl list-units >/dev/null 2>&1 && exit; sleep 1; done; exit 1'  # 等 systemd 準備好
docker exec -i $box bash -c "umask 022; mkdir -p /opt/ai-workbench /etc/ai-workbench /fake"
tar -C "$root" -c deploy src pyproject.toml README.md LICENSE config | docker exec -i $box tar -xm -C /opt/ai-workbench --no-same-owner
[ -z "${E2E_CA:-}" ] || docker exec -i $box tee /fake/ca.crt <"$E2E_CA" >/dev/null
docker exec -i $box tee /etc/ai-workbench/cloud.env >/dev/null <<E2
NTFY_TOPIC=$topic
NTFY_SERVER=http://127.0.0.1:2586
AIW_NO_SWAP=1
E2
# 假的 ntfy：每則推播寫一行
docker exec -i $box tee /fake/ntfy.py >/dev/null <<'P'
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"])).decode()
        open("/fake/pushes", "a").write(body.replace("\n", " ") + "\n")
        self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
HTTPServer(("127.0.0.1", 2586), H).serve_forever()
P
# 假的 tailscale：up 印出和真的一樣的提示，等 /fake/approved 出現才算加入
docker exec -i $box tee /usr/bin/tailscale >/dev/null <<'T'
#!/bin/bash
echo "$*" >>/fake/tailscale.log
case $1 in
  status) [ -e /fake/approved ] && s=Running || s=NeedsLogin
    echo "{\"BackendState\":\"$s\",\"Self\":{\"DNSName\":\"aiw-cloud.example.ts.net.\",\"TailscaleIPs\":[\"100.64.0.9\"]}}" ;;
  up) printf '\nTo authenticate, visit:\n\n\thttps://login.tailscale.com/a/0123456789abcdef\n\n' >&2
    until [ -e /fake/approved ]; do sleep 1; done; echo Success. >&2 ;;
  serve) [[ $* == *status* ]] && echo '{}' || { echo "Press Ctrl+C to exit."; exec sleep infinity; } ;;
  version) echo 1.92.0 ;;
esac
T
in_box 'chmod +x /usr/bin/tailscale; chmod 777 /fake; install -m 666 /dev/null /fake/tailscale.log; systemd-run -q --unit fake-ntfy python3 /fake/ntfy.py'

proxy=()
[ -z "${E2E_PROXY:-}" ] || proxy=(-e "https_proxy=$E2E_PROXY" -e "no_proxy=127.0.0.1,localhost"
  -e NODE_EXTRA_CA_CERTS=/fake/ca.crt -e PIP_CERT=/fake/ca.crt -e CURL_CA_BUNDLE=/fake/ca.crt)
start=$SECONDS
docker exec "${proxy[@]}" $box bash /opt/ai-workbench/deploy/cloud/install.sh
echo "install.sh: $((SECONDS - start)) 秒"

must "核准連結推到手機" 'for i in $(seq 30); do grep -q login.tailscale.com/a/0123456789abcdef /fake/pushes && exit; sleep 1; done; exit 1'
must "核准前 SSH 開著" 'ufw status | grep -q "^22/tcp .*LIMIT"'
must "核准前 Gateway 沒有開" '! curl -s -m 3 http://127.0.0.1:18789/healthz'
must "SSH 不收密碼" 'install -d -m 755 /run/sshd; sshd -T | grep -qx "passwordauthentication no"'
must "aiw 沒有 sudo" '! id -nG aiw | grep -qw sudo'
in_box 'touch /fake/approved'
must "核准後自動做完" 'for i in $(seq 80); do grep -q 雲端主機好了 /fake/pushes && exit; sleep 5; done; exit 1'
must "核准後公開的 SSH 關了" '! ufw status | grep -q "^22/tcp"'
# 有 IPv6 的機器上，OpenClaw 會同時聽 127.0.0.1 和 ::1，兩個都只有本機連得到
must "Gateway 只聽本機" 'a=$(ss -ltnH "sport = :18789" | tr -s " " | cut -d" " -f4); echo "$a" | grep -qxF 127.0.0.1:18789 && ! echo "$a" | grep -vxF -e 127.0.0.1:18789 -e "[::1]:18789"'
must "用自己的標籤加入" 'grep -q -- "--advertise-tags=tag:aiw-cloud" /fake/tailscale.log'
u='runuser -u aiw -- env HOME=/home/aiw XDG_RUNTIME_DIR=/run/user/$(id -u aiw) PATH=/opt/node/bin:/opt/openclaw/bin:/usr/local/bin:/usr/bin:/bin'
must "祕書背景程序在跑" "$u systemctl --user is-active aiw-secretary"
must "三個排程各一個" "[ \$($u openclaw automations list --all --json | grep -c '\"name\": \"祕書') = 3 ]"
must "雲端規則寫進 AGENTS.md 一次" '[ $(grep -c aiw-cloud-rules /home/aiw/.openclaw/workspace/AGENTS.md) = 1 ]'
must "設定只有 aiw 讀得到" '[ $(stat -c %a /home/aiw/data/config/secretary.toml) = 600 ] && [ $(stat -c %a /home/aiw) = 700 ]'

in_box "systemctl kill -s KILL user@\$(id -u aiw).service; sleep 2; systemctl start user@\$(id -u aiw).service"
must "全部被殺掉後自己回來" 'for i in $(seq 60); do curl -fs -m 5 http://127.0.0.1:18789/readyz && exit; sleep 5; done; exit 1'
in_box "$u systemctl --user stop openclaw-gateway; for i in 1 2 3; do $u systemctl --user mask --runtime openclaw-gateway >/dev/null 2>&1; $u /opt/ai-workbench/deploy/cloud/health.sh; done"
must "壞第 3 次還不吵" '! grep -q 雲端主機有問題 /fake/pushes'
in_box "for i in 1 2 3; do $u /opt/ai-workbench/deploy/cloud/health.sh; done"
must "救不回來才推播，只推一次" '[ $(grep -c 雲端主機有問題 /fake/pushes) = 1 ]'
in_box "$u systemctl --user unmask --runtime openclaw-gateway; $u systemctl --user start openclaw-gateway; for i in \$(seq 60); do curl -fs -m 5 http://127.0.0.1:18789/readyz >/dev/null && break; sleep 5; done; $u /opt/ai-workbench/deploy/cloud/health.sh" >/dev/null
must "恢復後說一聲" '[ $(grep -c 雲端主機恢復了 /fake/pushes) = 1 ]'
before=$(in_box 'wc -l </fake/pushes')
# 當作上次設定到一半就斷了：工具限制還沒套用
key='jq -r .gateway.auth.token /home/aiw/.openclaw/openclaw.json'
token=$(in_box "$key")
in_box "rm /var/lib/aiw-onboarded; $u sh -c 'cd ~/.openclaw && jq \"del(.tools.elevated)\" openclaw.json >x && cat x >openclaw.json && rm x'"
docker exec "${proxy[@]}" $box bash /opt/ai-workbench/deploy/cloud/install.sh >/dev/null
must "重跑一次不會壞、不會重複通知" "for i in \$(seq 90); do [ \$(systemctl show -P ActiveState aiw-join) = inactive ] && break; sleep 5; done; [ \$(systemctl show -P Result aiw-join) = success ] && [ \$(wc -l </fake/pushes) = $before ] && ! ufw status | grep -q '^22/tcp'"
must "設定到一半斷掉，重跑會補上工具限制" "$u openclaw config get tools.elevated.enabled --json | grep -qx false"
must "重跑不會換掉登入用的 token" "[ \$($key) = $token ]"

# 備份 → 改壞 → 還原
ready='for i in $(seq 60); do curl -fs -m 5 http://127.0.0.1:18789/readyz >/dev/null && break; sleep 5; done'
in_box "$u secretary commit add 雲端承諾 --due +2d; $u secretary work add 雲端工作 --check true; echo 雲端筆記 | $u tee /home/aiw/.openclaw/workspace/note.txt" >/dev/null
for _ in 1 2 3 4; do in_box "$u /opt/ai-workbench/deploy/cloud/backup.sh" >/dev/null; sleep 1; done
# tar 第一次說檔案在變，之後正常；再來每次都說
in_box "printf '%s\n' '#!/bin/sh' '[ ! -e /home/aiw/.tar-always ] && [ ! -e /home/aiw/.tar-once ] || { rm -f /home/aiw/.tar-once; exit 1; }' 'exec /usr/bin/tar \"\$@\"' >/usr/local/bin/tar; chmod 755 /usr/local/bin/tar; $u touch /home/aiw/.tar-once"
must "打包時檔案剛好在變會重做" "$u /opt/ai-workbench/deploy/cloud/backup.sh && [ ! -e /home/aiw/.tar-once ]"
in_box "$u touch /home/aiw/.tar-always"
must "一直在變就算失敗，不留半包" "n=\$(ls -A /home/aiw/backups); ! $u /opt/ai-workbench/deploy/cloud/backup.sh && [ \"\$(ls -A /home/aiw/backups)\" = \"\$n\" ]"
in_box 'rm /usr/local/bin/tar /home/aiw/.tar-always'
must "備份只留最近 3 包" '[ $(ls -d /home/aiw/backups/aiw-2* | wc -l) = 3 ]'
must "備份只有 aiw 讀得到" '[ $(stat -c %a $(ls -d /home/aiw/backups/aiw-2* | tail -1)) = 700 ]'
in_box "$u sh -c 'rm -rf /home/aiw/.openclaw/workspace/note.txt /home/aiw/data/secretary; echo 壞掉 >/home/aiw/.openclaw/openclaw.json'"
restore=/opt/ai-workbench/deploy/cloud/restore.sh
last=$(in_box 'ls -d /home/aiw/backups/aiw-2* | tail -1')
broken() { in_box "$u sh -c 'rm -rf ~/broken; cp -r $last ~/broken; cd ~/broken; $1'"; }
refused="! $restore /home/aiw/broken && ! ls -d /home/aiw/before-restore-* && [ \"\$(cat /home/aiw/.openclaw/openclaw.json)\" = 壞掉 ]"
broken 'echo x >>data.tar.gz'
must "壞掉的備份不會還原" "$refused"
broken 'grep openclaw SHA256SUMS >s; cat s s >SHA256SUMS; rm s'
must "雜湊清單少一個檔案不會還原" "$refused"
broken 'tar -czf data.tar.gz SHA256SUMS; sha256sum openclaw.tar.gz data.tar.gz >SHA256SUMS'
must "少了祕書資料的備份不會還原" "$refused"
broken 'ln -s /home/aiw/data data; tar -czf data.tar.gz data; sha256sum openclaw.tar.gz data.tar.gz >SHA256SUMS'
must "資料夾其實是連結的備份不會還原" "$refused"
broken 'rm data.tar.gz; ln -s /etc/shadow data.tar.gz; echo "$(printf 0%.0s $(seq 64))  data.tar.gz" >SHA256SUMS'
must "不會用 root 的身分讀備份指到的檔案" "$refused"
# 讓最後一步的搬移失敗：兩個資料夾都要換回原樣
in_box "printf '%s\n' '#!/bin/sh' 'case \"\$*\" in */data\ /home/aiw/data) [ -e /home/aiw/.no-mv ] && rm /home/aiw/.no-mv && exit 1;; esac' 'exec /usr/bin/mv \"\$@\"' >/usr/local/bin/mv; chmod 755 /usr/local/bin/mv; $u touch /home/aiw/.no-mv /home/aiw/data/舊的"
must "搬到一半失敗會換回原樣" "! $restore $last && [ ! -e /home/aiw/.no-mv ] && [ \"\$(cat /home/aiw/.openclaw/openclaw.json)\" = 壞掉 ] && [ -e /home/aiw/data/舊的 ] && ! ls -d /home/aiw/before-restore-* /home/aiw/restore-*"
# 在終端機裡跑，服務正在停的時候連線斷掉：資料不動，服務重新啟動
docker exec -i $box tee /fake/hangup.py >/dev/null <<'P'
import glob, os, pty, sys, time
before = set(glob.glob("/home/aiw/before-restore-*"))
pid, terminal = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
while set(glob.glob("/home/aiw/before-restore-*")) == before:
    time.sleep(0.05)
os.close(terminal)
os.waitpid(pid, 0)
P
in_box 'rm /usr/local/bin/mv; ls -d /home/aiw/before-restore-* >/fake/olds 2>/dev/null; true'
must "停服務時終端機斷線，會換回原樣並重新啟動" "python3 /fake/hangup.py $restore $last; [ -e /home/aiw/data/舊的 ] && [ -e /home/aiw/.openclaw/openclaw.json ] && [ \"\$(ls -d /home/aiw/before-restore-* 2>/dev/null)\" = \"\$(cat /fake/olds)\" ] && [ \$(systemctl show -P ActiveState aiw-join) != inactive ]"
# 真的還原一次，並在換好之後、服務重新啟動之前打斷它（像 SSH 斷線）：下面的檢查要照樣全過
in_box "printf '%s\n' '#!/bin/sh' '[ \"\$1\" != doctor ] || { touch /home/aiw/.at-doctor; sleep 5; }' 'exec /opt/openclaw/bin/openclaw \"\$@\"' >/opt/node/bin/openclaw; chmod 755 /opt/node/bin/openclaw"
must "換好之後被打斷，會用失敗結束" "$restore $last & p=\$!; until [ -e /home/aiw/.at-doctor ]; do sleep 1; done; kill -HUP \$p; ! wait \$p"
in_box 'rm /opt/node/bin/openclaw /home/aiw/.at-doctor'
must "還原後 Gateway 起得來" "$ready; curl -fs http://127.0.0.1:18789/readyz"
must "記事回來了" 'grep -q 雲端筆記 /home/aiw/.openclaw/workspace/note.txt'
must "承諾和工作回來了" "$u secretary commit list | grep -q 雲端承諾 && $u secretary work list | grep -q 雲端工作"
must "設定回來了" "[ \$($key) = $token ]"
must "還原後三個排程還是各一個" "[ \$($u openclaw automations list --all --json | grep -c '\"name\": \"祕書') = 3 ]"
must "還原後祕書、健康檢查、備份都在跑" "for i in \$(seq 60); do [ \$(systemctl show -P ActiveState aiw-join) = inactive ] && break; sleep 5; done; for s in aiw-secretary.service aiw-health.timer aiw-backup.timer; do $u systemctl --user is-active \$s || exit 1; done"

sleep 60
echo "閒置 1 分鐘後的記憶體（MiB，上限 2048）："
in_box 'ps -eo rss,args --sort -rss | head -6 | cut -c1-110; ps -eo pss --no-headers | awk "{s+=\$1} END {print \"全部行程合計（PSS）\", int(s/1024)}"'
docker stats --no-stream --format '含檔案快取 {{.MemUsage}}  CPU {{.CPUPerc}}' $box
