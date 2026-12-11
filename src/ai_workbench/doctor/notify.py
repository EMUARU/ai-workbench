"""Reach the owner: inside OpenClaw when it is up, otherwise a Windows notification.

Every message is also appended to ``owner-actions.md`` in the state folder, so
nothing is lost when both channels are down.
"""

from __future__ import annotations

import base64
from pathlib import Path

from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.system import System

_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode('{title}')) | Out-Null
$x.Item(1).AppendChild($t.CreateTextNode('{body}')) | Out-Null
$n = [Windows.UI.Notifications.ToastNotification]::new($t)
$app = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show($n)
"""


def _ps_quote(text: str) -> str:
    return text.replace("'", "''").replace("\n", " ")


def toast_command(title: str, body: str) -> list[str]:
    script = _TOAST.format(title=_ps_quote(title), body=_ps_quote(body[:250]))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


# openclaw.cmd is a batch file: cmd.exe cuts an argument at a newline and treats
# these characters specially, so the rest of the command (``--mode now``) was lost
# and the Gateway fell back to ``next-heartbeat`` ("No enabled ordinary scheduled
# session job can receive this wake"). Keep the text on one line, free of them.
_CMD_UNSAFE = str.maketrans({c: " " for c in '"%^&|<>!\r\n\t'})


def one_line(text: str, limit: int = 900) -> str:
    text = text.replace("\n", "。").translate(_CMD_UNSAFE)
    text = " ".join(text.split())
    while "。。" in text:
        text = text.replace("。。", "。")
    return text[:limit]


def openclaw_event_command(cfg: DoctorConfig, text: str) -> list[str]:
    """Flags go before ``--text`` so nothing after the text can be cut off."""
    cmd = [cfg.openclaw, "system", "event", "--mode", "now"]
    if cfg.notify_session_key:
        cmd += ["--session-key", cfg.notify_session_key]
    return [*cmd, "--text", text]


class Notifier:
    def __init__(self, sys: System, cfg: DoctorConfig, gateway_up: bool = True) -> None:
        self.sys = sys
        self.cfg = cfg
        self.gateway_up = gateway_up
        self.sent: list[str] = []

    def notify(self, title: str, body: str) -> list[str]:
        """Send through every available channel; return the channels that worked."""
        channels: list[str] = []
        self._append_file(title, body)
        channels.append("file")
        if self.cfg.notify_openclaw and self.gateway_up:
            text = one_line(
                f"[平台自我修復] {title}。{body}。"
                "請用一兩句白話轉告主人，照抄「你要做的唯一一步」，不要自己執行它。"
            )
            if self.sys.run(openclaw_event_command(self.cfg, text), 60).rc == 0:
                channels.append("openclaw")
        if self.cfg.notify_toast and self.sys.run(toast_command(title, body), 60).rc == 0:
            channels.append("toast")
        self.sent.append(title)
        return channels

    def _append_file(self, title: str, body: str) -> None:
        path = Path(self.cfg.state_dir) / "owner-actions.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = self.sys.now().astimezone().strftime("%Y-%m-%d %H:%M")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n## {stamp} {title}\n\n{body}\n")
