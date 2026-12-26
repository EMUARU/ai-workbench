#!/bin/sh
# AI Workbench on Linux (docs/setup.md): puts our program into a folder of its own and opens
# the setup page. No administrator rights. Run it again to update.
set -eu

VERSION="" # the release fills these two in
SHA256=""
ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/ai-workbench"
VENV="$ROOT/app/venv"
COMMAND="$HOME/.local/bin/ai-workbench-setup"

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

[ "$(uname -s)" = Linux ] || fail "這是 Linux 用的。Windows 請用 .exe 安裝檔"
[ "$(id -u)" != 0 ] || [ -n "${AI_WORKBENCH_ROOT_OK:-}" ] || fail "請用你自己的帳號執行，不要用 root 或 sudo"

python=""
for name in python3.13 python3.12 python3; do
    if command -v "$name" >/dev/null && "$name" -c \
        'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        python=$name
        break
    fi
done
[ -n "$python" ] || fail "要有 Python 3.12 以上和 venv。Ubuntu 24.04 請先執行：sudo apt install python3-venv"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
wheel="${AI_WORKBENCH_WHEEL:-}" # a file that is already here (tests)
if [ -z "$wheel" ]; then
    [ -n "$VERSION" ] || fail "這份沒有版本。請從下載頁拿：https://github.com/EMUARU/ai-workbench/releases"
    wheel="$work/ai_workbench-$VERSION-py3-none-any.whl"
    # Python is there anyway; curl is not on every computer
    "$python" -c 'import sys, urllib.request; urllib.request.urlretrieve(*sys.argv[1:])' \
        "${AI_WORKBENCH_FROM:-https://github.com/EMUARU/ai-workbench/releases/download/v$VERSION}/${wheel##*/}" \
        "$wheel" || fail "下載不了，請看看網路再試一次"
    echo "$SHA256  $wheel" | sha256sum -c --quiet - || fail "下載到的檔案不對，請再試一次"
fi

if [ -x "$VENV/bin/python" ]; then # an update: everything stops, and setup starts it again
    code=0
    "$VENV/bin/python" -m ai_workbench.setup --root "$ROOT" stop || code=$?
    [ "$code" != 3 ] || fail "設定頁還在安裝，或登入的視窗還開著。做完或關掉後再試一次"
fi
mkdir -p "$ROOT/app" "$(dirname "$COMMAND")"
# until the new one is complete, the old one can come back
back() {
    code=$?
    rm -rf "$work"
    if [ -d "$VENV.old" ]; then
        rm -rf "$VENV"
        mv "$VENV.old" "$VENV"
        echo "沒有裝成，舊的版本還在。執行 $COMMAND 就會再跑起來" >&2
    fi
    exit "$code"
}
trap back EXIT
trap 'exit 130' INT TERM HUP
if [ -d "$VENV.old" ]; then # the computer went off in the middle
    rm -rf "$VENV"
elif [ -d "$VENV" ]; then
    mv "$VENV" "$VENV.old"
fi
# --copies: OpenClaw does not run a Python that is a link
"$python" -m venv --copies "$VENV"
"$VENV/bin/python" -m pip install -q --disable-pip-version-check "$wheel"
"$VENV/bin/python" -m ai_workbench.setup --root "$ROOT" questions >/dev/null
rm -rf "$VENV.old"

quoted=$(printf '%s' "$ROOT" | sed "s/'/'\\\\''/g")
cat >"$COMMAND" <<END
#!/bin/sh
# AI Workbench: the setup page, or any command of "python -m ai_workbench.setup"
[ \$# -gt 0 ] || set -- wizard
exec '$quoted/app/venv/bin/python' -m ai_workbench.setup --root '$quoted' "\$@"
END
chmod 755 "$COMMAND"
echo "裝好了。之後要改設定，執行：$COMMAND"
[ "${1:-}" != --no-wizard ] || exit 0
trap - EXIT INT TERM HUP
rm -rf "$work"
exec "$COMMAND" wizard
