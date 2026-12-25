#!/usr/bin/env bash
# 把一台乾淨的 Ubuntu 24.04 變成雲端試用主機。cloud-init 第一次開機時用 root 跑；可以重跑。
# 只裝東西，不登入任何帳號。加入 Tailscale 和啟動服務在 join.sh。
set -euo pipefail
umask 022  # OpenClaw 不載入誰都能改的外掛資料夾
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"
# shellcheck source=versions.env
. "$here/versions.env"

[ "$(id -u)" = 0 ] || { echo "要用 root 跑" >&2; exit 1; }
[[ ${NTFY_TOPIC:-} =~ ^[A-Za-z0-9_-]{24,64}$ ]] || {
  echo "$AIW_ENV 沒有合格的 NTFY_TOPIC" >&2
  exit 1
}

export HOME=/root  # cloud-init 不一定會設

log "系統套件"
apt_get update
apt_get install -y ca-certificates curl git jq openssh-server python3-venv \
  unattended-upgrades ufw xz-utils
trap 'push "雲端主機沒裝成" "停在 install.sh 第 $LINENO 行。跟 Claude 說「看雲端主機的安裝」" || true' ERR
timedatectl set-timezone Asia/Taipei
install -m 644 "$here/units/52-aiw-upgrades" /etc/apt/apt.conf.d/52-aiw-upgrades

log "防火牆與 SSH：加入 Tailscale 前只開 SSH（限金鑰），加入後由 join.sh 關掉"
install -D -m 644 "$here/units/sshd-aiw.conf" /etc/ssh/sshd_config.d/00-aiw.conf
install -d -m 755 /run/sshd  # 24.04 用 socket 啟動 sshd，沒人連過之前這個資料夾不存在
sshd -t
systemctl try-reload-or-restart ssh
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw allow in on tailscale0 >/dev/null
[ -e /var/lib/aiw-joined ] || ufw limit 22/tcp >/dev/null
ufw --force enable >/dev/null

if [ -z "${AIW_NO_SWAP:-}" ] && ! grep -q "^/swapfile " /etc/fstab; then  # fstab 最後才寫，寫了才算做完
  log "2 GB 交換空間"
  swapoff /swapfile 2>/dev/null || true
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >>/etc/fstab
fi

log "使用者 $AIW_USER（沒有 sudo）"
id "$AIW_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$AIW_USER"
chmod 700 "$AIW_HOME"
loginctl enable-linger "$AIW_USER"
for _ in $(seq 30); do
  [ -S "/run/user/$(id -u "$AIW_USER")/bus" ] && break
  sleep 1
done
if [ -s /root/.ssh/authorized_keys ]; then  # 同一把金鑰：筆電用 aiw 的身分抓備份
  as_user mkdir -p -m 700 .ssh
  put .ssh/authorized_keys </root/.ssh/authorized_keys
fi

if [ "$(/opt/node/bin/node -v 2>/dev/null)" != "v$NODE_VERSION" ]; then
  log "Node $NODE_VERSION"
  tmp=$(mktemp -d)
  curl -fsSL -o "$tmp/node.tar.xz" \
    "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz"
  echo "$NODE_SHA256  $tmp/node.tar.xz" | sha256sum -c --quiet
  rm -rf /opt/node /opt/node.new
  mkdir /opt/node.new
  tar -xJf "$tmp/node.tar.xz" -C /opt/node.new --strip-components 1 --no-same-owner
  mv /opt/node.new /opt/node  # 整包解完才換上，中途斷掉重跑會重裝
  rm -rf "$tmp"
fi

if [[ $(openclaw --version 2>/dev/null) != *"$OPENCLAW_VERSION"* ]]; then
  log "OpenClaw $OPENCLAW_VERSION"
  npm install -g --prefix /opt/openclaw --no-fund --no-audit --loglevel=error \
    --allow-scripts=openclaw "openclaw@$OPENCLAW_VERSION"
fi

if ! command -v tailscale >/dev/null; then
  log "Tailscale（官方 apt 來源）"
  install_tailscale
fi

log "祕書"
[ -x /opt/aiw-venv/bin/pip ] || python3 -m venv /opt/aiw-venv
/opt/aiw-venv/bin/pip install --quiet "$AIW_REPO"
install -m 755 "$here/units/secretary.sh" /usr/local/bin/secretary
as_user mkdir -p data/config data/secretary data/work-backups .config/systemd/user
conf=$AIW_HOME/data/config/secretary.toml
[ -e "$conf" ] || sed "s|^ntfy_topic = \"\"|ntfy_topic = \"$NTFY_TOPIC\"|;s|^ntfy_server = .*|ntfy_server = \"$NTFY_SERVER\"|" \
  "$here/secretary.cloud.toml" | put "$conf"

if [ ! -e /var/lib/aiw-onboarded ]; then  # 上次停在一半就整段重做
  log "OpenClaw 設定（還沒有登入任何模型）"
  as_user openclaw onboard --non-interactive --accept-risk --skip-health --mode local \
    --auth-choice skip --gateway-bind loopback --gateway-auth token --tailscale serve \
    --no-install-daemon --skip-channels --skip-skills --skip-search --skip-hooks --skip-ui \
    --json >/dev/null
  jq '{agents}' "$here/openclaw.cloud.json" | as_user openclaw config patch --stdin >/dev/null
  touch /var/lib/aiw-onboarded
fi
# 工具限制每次都套用並核對，不靠第一次有沒有做完。模型是主人可以改的，只在第一次設
jq '{tools}' "$here/openclaw.cloud.json" | as_user openclaw config patch --stdin >/dev/null
as_user openclaw config get tools --json |
  jq -e --slurpfile want "$here/openclaw.cloud.json" 'contains($want[0].tools)' >/dev/null || {
  log "工具限制沒有套用"
  false
}

log "背景服務"
for unit in aiw-secretary.service aiw-health.service aiw-health.timer \
  aiw-backup.service aiw-backup-failed.service aiw-backup.timer; do
  put ".config/systemd/user/$unit" <"$here/units/$unit"
done
as_user systemctl --user daemon-reload
install -m 644 "$here/units/aiw-join.service" /etc/systemd/system/aiw-join.service
systemctl daemon-reload
systemctl enable aiw-join.service
systemctl restart --no-block aiw-join.service
log "裝好了，等主人在手機上核准這台主機"
