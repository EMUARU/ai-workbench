import contextlib
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ai_workbench.secretary import claude_login, claude_reminder, cli, push
from ai_workbench.secretary.config import SecretaryConfig

TZ = ZoneInfo("Asia/Taipei")
END = datetime(2027, 1, 19, 11, 3, tzinfo=TZ)  # so it may end from 1/16 on
END_MS = END.timestamp() * 1000


@pytest.fixture
def creds(tmp_path):
    class Creds:
        path = tmp_path / "c.json"

        def write(self, token="TOKEN-SECRET", end=END_MS):
            oauth = {
                "accessToken": token,
                "refreshToken": token,
                "expiresAt": END_MS,
                "refreshTokenExpiresAt": end,
            }
            self.path.write_text(json.dumps({"claudeAiOauth": oauth}), encoding="utf-8")

    c = Creds()
    c.write()
    return c


def test_a_month_day_by_day(creds, tmp_path):
    """Walk the whole month in 30-minute rounds, as the watcher does."""
    pushes, now = [], END - timedelta(days=30)
    while now < END:

        def send(text, how, at=now):
            pushes.append((at, text, how))
            return True

        claude_reminder.remind(tmp_path / "s.json", now, send, creds.path)
        now += timedelta(minutes=30)
    days = [n.date().isoformat() for n, *_ in pushes]
    assert days[0] == "2027-01-13" and len(days) == len(set(days)) == 7
    assert pushes[0][1] == "Claude 登入最快 1/16 到期（3 天後）"
    assert pushes[-1][1] == "Claude 登入隨時會到期"
    assert "SECRET" not in str(pushes)


def test_signing_in_again_stops_the_reminder(creds, tmp_path):
    now = END - timedelta(days=4)
    assert claude_reminder.remind(tmp_path / "s", now, lambda *a: True, creds.path)
    creds.write(end=(END + timedelta(days=30)).timestamp() * 1000)
    later = now + timedelta(days=1)
    assert not claude_reminder.remind(tmp_path / "s", later, lambda *a: True, creds.path)


def test_signed_out_is_reported_only_if_there_was_a_sign_in(creds, tmp_path):
    now, got = END - timedelta(days=20), []

    def send(text, how):
        got.append((text, how))
        return True

    creds.write(token="")
    assert not claude_reminder.remind(tmp_path / "s", now, send, creds.path)
    creds.write()
    claude_reminder.remind(tmp_path / "s", now, send, creds.path)
    assert got == []
    creds.write(token="")
    assert claude_reminder.remind(tmp_path / "s", now, send, creds.path)
    assert "已失效" in got[0][0] and "桌面" in got[0][1]


def test_a_failed_push_is_tried_again(creds, tmp_path):
    now, calls, answers = END - timedelta(days=4), [], [False, True]

    def send(text, how):
        calls.append(text)
        return answers[len(calls) - 1]

    for i in range(4):
        claude_reminder.remind(tmp_path / "s", now + i * timedelta(minutes=30), send, creds.path)
    assert len(calls) == 2  # failed, worked, then quiet for the day


def test_an_unwritable_state_file_does_not_repeat_the_push(creds, tmp_path, monkeypatch):
    def denied(*args):
        raise PermissionError

    monkeypatch.setattr(claude_reminder.os, "replace", denied)
    now, calls = END - timedelta(days=4), []
    for _ in range(3):
        with contextlib.suppress(PermissionError):
            claude_reminder.remind(
                tmp_path / "s", now, lambda t, how: calls.append(t) or True, creds.path
            )
    assert len(calls) == 1


def test_a_late_evening_end_still_gives_three_days(creds, tmp_path):
    late = END.replace(hour=23, minute=30)
    creds.write(end=late.timestamp() * 1000)
    morning = datetime(2027, 1, 13, 8, 0, tzinfo=TZ)
    assert claude_reminder.title(creds.path, morning) == "Claude 登入最快 1/16 到期（3 天後）"
    assert claude_reminder.title(creds.path, morning - timedelta(days=1)) is None


def test_sign_out_after_a_night_is_noticed(creds, tmp_path):
    now = END - timedelta(days=20)
    claude_reminder.remind(tmp_path / "s", now, None, creds.path)  # quiet hours: only noted
    creds.write(token="")
    assert claude_reminder.remind(tmp_path / "s", now, lambda *a: True, creds.path)


@pytest.mark.parametrize("end", [None, "x", True, 1e300, float("nan")])
def test_unknown_end_is_silent(creds, end):
    creds.write(end=end)
    assert claude_reminder.title(creds.path, END) is None


def test_half_written_file_is_silent(creds):
    creds.path.write_text("{", encoding="utf-8")
    assert claude_reminder.title(creds.path, END) is None


def test_watcher_pushes_outside_quiet_hours_only(creds, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "SEND", lambda url, body, h, t: sent.append(json.loads(body)) or 200)
    monkeypatch.setattr(claude_login, "credentials_path", lambda: creds.path)
    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "st"), ntfy_enabled=True, claude_login_renew=True, ntfy_topic="t"
    )

    class Clock:
        hour = 3

        def now(self):
            return (END - timedelta(days=4)).replace(hour=self.hour)

    clock = Clock()
    assert not cli._remind_claude_login(clock, cfg)
    clock.hour = 9
    assert cli._remind_claude_login(clock, cfg)
    assert len(sent) == 1 and "重新登入 AI" in sent[0]["message"]
