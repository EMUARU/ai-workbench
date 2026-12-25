"""The phone panel (#63, #66): what it shows, who may open it, and that it changes nothing."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai_workbench.panel import preview, server, view
from ai_workbench.router import usage
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.prep import DecisionStore
from ai_workbench.secretary.work import WorkStore

ROOT = Path(__file__).parents[1]
TPE = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 12, 25, 9, 30, tzinfo=TPE)
NODE = shutil.which("node")
OWNER = "owner@example.com"


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "incidents").mkdir()
    return SecretaryConfig(
        commitments_file=str(tmp_path / "commitments.jsonl"),
        decisions_file=str(tmp_path / "decisions.jsonl"),
        work_file=str(tmp_path / "work.sqlite3"),
        quota_ledger=str(tmp_path / "quota-daily.csv"),
        incident_dir=str(tmp_path / "incidents"),
        state_dir=str(tmp_path / "state"),
        prep_enabled=True,
        panel_owner_login=OWNER,
        quota_stop={"claude": 70},
    )


def reading(cfg, provider, window, used, *, ago=timedelta(0), reset=timedelta(days=3)):
    at = NOW - ago
    usage.record_quota(cfg.quota_file, at, provider, window, used, (NOW + reset).isoformat())


def windows(cfg, provider, now=NOW):
    vendors = {v["id"]: v for v in view.snapshot(cfg, now)["quota"]["items"]}
    return {w["window"]: w for w in vendors[provider]["windows"]}


# --- quota: an old number is never shown as the current one -----------------------------


def test_fresh_reading_is_shown_until_it_is_an_hour_old(cfg):
    reading(cfg, "chatgpt", "weekly", 38, ago=timedelta(minutes=10))
    w = windows(cfg, "chatgpt")["weekly"]
    assert w["used"] == 38
    assert datetime.fromisoformat(w["valid_until"]) == NOW + timedelta(minutes=50)


def test_reading_stops_counting_at_its_reset(cfg):
    reading(cfg, "chatgpt", "5h", 90, reset=timedelta(minutes=5))
    w = windows(cfg, "chatgpt")["5h"]
    assert datetime.fromisoformat(w["valid_until"]) == NOW + timedelta(minutes=5)


def test_old_reading_is_unknown_and_named_as_the_last_one(cfg):
    reading(cfg, "claude", "weekly", 40, ago=timedelta(hours=3))
    w = windows(cfg, "claude")["weekly"]
    assert w["used"] is None and w["valid_until"] == ""
    assert w["last_used"] == 40
    assert datetime.fromisoformat(w["last_at"]) == NOW - timedelta(hours=3)


def test_last_number_from_before_a_reset_is_not_mentioned(cfg):
    reading(cfg, "claude", "weekly", 95, ago=timedelta(hours=3), reset=-timedelta(hours=1))
    w = windows(cfg, "claude")["weekly"]
    assert w["used"] is None and w["last_used"] is None


def test_failed_reading_after_a_good_one_is_unknown(cfg):
    reading(cfg, "claude", "weekly", 40, ago=timedelta(minutes=20))
    usage.failed_reading(cfg.quota_file, "claude", NOW, "x", ("weekly",), refresh="r")
    assert windows(cfg, "claude")["weekly"]["used"] is None


@given(ago=st.integers(-20, 600), reset=st.integers(-600, 600), used=st.integers(0, 100))
def test_number_shown_implies_fresh_and_not_reset(tmp_path_factory, ago, reset, used):
    """docs/panel.md, invariant 1."""
    path = tmp_path_factory.mktemp("q") / "quota-daily.csv"
    cfg = SecretaryConfig(quota_ledger=str(path))
    minute = timedelta(minutes=1)
    reading(cfg, "chatgpt", "weekly", used, ago=ago * minute, reset=reset * minute)
    w = windows(cfg, "chatgpt")["weekly"]
    if w["used"] is not None:
        until = datetime.fromisoformat(w["valid_until"])
        assert until >= NOW
        assert until <= NOW + (60 - ago) * minute and until <= NOW + reset * minute


def test_every_enabled_vendor_is_listed_even_without_a_reading(cfg):
    ids = [v["id"] for v in view.snapshot(cfg, NOW)["quota"]["items"]]
    assert ids == ["chatgpt", "claude", "muse"]  # codex shares ChatGPT's; gemini is off


def test_low_marks_the_owners_own_stop_line(cfg):
    reading(cfg, "claude", "weekly", 71)
    reading(cfg, "chatgpt", "weekly", 71)
    assert windows(cfg, "claude")["weekly"]["low"] is True  # quota_stop: 70
    assert windows(cfg, "chatgpt")["weekly"]["low"] is False  # quota_warn_pct: 80


def test_a_window_that_may_be_full_is_passed_on(cfg):
    """A reading with a wrong time that says 100% must not look like plain "unknown"."""
    reading(cfg, "claude", "5h", 100, ago=-timedelta(hours=2), reset=timedelta(hours=4))
    w = windows(cfg, "claude")["5h"]
    assert w["used"] is None
    assert datetime.fromisoformat(w["maybe_full_until"]) == NOW + timedelta(hours=4)


def test_last_number_carries_its_own_reset(cfg):
    reading(cfg, "claude", "5h", 90, ago=timedelta(hours=2), reset=timedelta(minutes=30))
    w = windows(cfg, "claude")["5h"]
    assert w["last_used"] == 90
    assert datetime.fromisoformat(w["last_reset"]) == NOW + timedelta(minutes=30)


def test_split_is_left_out_when_it_is_about_another_number(cfg):
    reading(cfg, "chatgpt", "weekly", 95, ago=-timedelta(hours=2))
    reading(cfg, "chatgpt", "weekly", 20)
    from ai_workbench.router import attribution

    attribution.log_coverage(
        cfg.quota_file.with_name(attribution.ACTIVITY_FILE), NOW - timedelta(hours=1), NOW
    )
    item = view.snapshot(cfg, NOW)["quota"]["items"][0]
    assert item["windows"][1]["used"] == 20 and item["split"] is None


# --- what needs the owner ---------------------------------------------------------------


def delivered(cfg, tmp_path, goal="補測試"):
    from ai_workbench.doctor.system import RealSystem
    from ai_workbench.secretary import work

    store = WorkStore(cfg.work_file)
    t = store.add(goal, [["python3", "-c", "pass"]], NOW, cwd=str(tmp_path))
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    work.verify(store, t.id, RealSystem(), NOW)
    return store.deliver(t.id, "https://example.com/pr/1", NOW)


def test_decisions_and_delivered_work_need_the_owner(cfg, tmp_path):
    d = DecisionStore(cfg.decisions_file).add("要換嗎？", ["換", "不換"], 1, NOW)
    t = delivered(cfg, tmp_path)
    needs = view.snapshot(cfg, NOW)["needs"]["items"]
    assert [(n["kind"], n["id"]) for n in needs] == [("decision", d.id), ("accept", t.id)]
    assert needs[0]["options"] == ["換", "不換"] and needs[0]["recommend"] == 1
    assert needs[1]["checks"] == 1 and needs[1]["where"] == "https://example.com/pr/1"


def test_decisions_show_even_when_preparing_is_off(cfg):
    cfg.prep_enabled = False
    DecisionStore(cfg.decisions_file).add("q", ["a", "b"], 1, NOW)
    assert len(view.snapshot(cfg, NOW)["needs"]["items"]) == 1


def test_a_result_file_is_named_without_its_folder(cfg, tmp_path):
    from ai_workbench.doctor.system import RealSystem
    from ai_workbench.secretary import work

    (tmp_path / "report.md").write_text("x", encoding="utf-8")
    store = WorkStore(cfg.work_file)
    t = store.add("g", [["python3", "-c", "pass"]], NOW, output="report.md", cwd=str(tmp_path))
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    work.verify(store, t.id, RealSystem(), NOW)
    store.deliver(t.id, "", NOW)
    snap = view.snapshot(cfg, NOW)
    assert snap["needs"]["items"][0]["where"] == "report.md"
    assert str(tmp_path) not in json.dumps(snap)


@pytest.mark.parametrize(
    ("where", "shown"),
    [
        (r"D:\work\private\a.md", "a.md"),
        ("/home/x/a.md", "a.md"),
        ("聊天裡", "聊天裡"),
        (r"結果在 D:\work\private\a.md", "筆電上"),
        ("file:///D:/work/private/a.md", "筆電上"),
        ("~/private/a.md", "筆電上"),
        ("https://example.com/x 和 /home/x/private/a.md", "筆電上"),
        ("https://example.com/x，檔案在/home/x/private/a.md", "筆電上"),
        (r"結果在 D:\My Documents\secret client\a.md", "筆電上"),
        ("A/B 測試報告", "A/B 測試報告"),
        ("branch claude/foo", "branch claude/foo"),
        ("草稿/PR #134", "草稿/PR #134"),
        ("文件/a.md", "文件/a.md"),
        ("https://github.com/o/r/blob/main/文件/a.md",) * 2,
        ("https://github.com/home/r/mnt/x",) * 2,
        (r"https://github.com/o/r/pull/1;D:\work\secret\a.md", "筆電上"),
        (r"[PR](https://github.com/o/r/pull/1)(D:\work\a.md)", "筆電上"),
        ("https://github.com/o/r/pull/1,/home/x/private/a.md", "筆電上"),
        (r"D:\work\a.md 和 https://x.com/y", "筆電上"),
        (r"D:\My Docs\a.md", "a.md"),
        ("見https://example.com/x/y", "見https://example.com/x/y"),
        ("https://example.com/" + "a" * 600, "https://example.com/" + "a" * 600),
    ],
)
def test_where_the_result_is(where, shown):
    assert view._where(where) == shown


def test_a_decision_written_after_reading_the_web_says_so(cfg):
    DecisionStore(cfg.decisions_file).add("q", ["a", "b"], 1, NOW, untrusted=True)
    assert view.snapshot(cfg, NOW)["needs"]["items"][0]["untrusted"] is True


def test_check_commands_and_folders_stay_on_the_laptop(cfg, tmp_path):
    WorkStore(cfg.work_file).add("g", [["tool", "--key", "s3cret"]], NOW, cwd=str(tmp_path))
    text = json.dumps(view.snapshot(cfg, NOW), ensure_ascii=False)
    assert "s3cret" not in text and str(tmp_path) not in text


def test_accepted_work_is_gone_and_running_work_is_listed(cfg, tmp_path):
    t = delivered(cfg, tmp_path)
    store = WorkStore(cfg.work_file)
    store.accept(t.id, NOW, ref="chat")
    r = store.add("寫報告", [["true"]], NOW, cwd=str(tmp_path))
    store.start(r.id, "claude", NOW)
    snap = view.snapshot(cfg, NOW)
    assert snap["needs"]["items"] == []
    assert [(w["id"], w["state"]) for w in snap["work"]["items"]] == [(r.id, "running")]


def test_promises_come_soonest_first(cfg):
    store = CommitmentStore(cfg.commitments_file)
    store.add("沒期限", NOW)
    store.add("後天", NOW, due=(NOW + timedelta(days=2)).isoformat())
    store.add("明天", NOW, due=(NOW + timedelta(days=1)).isoformat())
    texts = [c["text"] for c in view.snapshot(cfg, NOW)["promises"]["items"]]
    assert texts == ["明天", "後天", "沒期限"]


# --- honest when something cannot be read ------------------------------------------------


def test_one_unreadable_file_is_said_and_does_not_hide_the_rest(cfg):
    Path(cfg.work_file).write_text("not a database", encoding="utf-8")
    CommitmentStore(cfg.commitments_file).add("還在", NOW)
    snap = view.snapshot(cfg, NOW)
    assert snap["work"]["ok"] is False and snap["work"]["items"] == []
    assert snap["needs"]["ok"] is False  # delivered work could be missing: not "nothing"
    assert snap["promises"]["ok"] is True and len(snap["promises"]["items"]) == 1


def test_broken_line_in_the_decision_log_is_said(cfg):
    DecisionStore(cfg.decisions_file).add("q", ["a", "b"], 1, NOW)
    with open(cfg.decisions_file, "a", encoding="utf-8") as fh:
        fh.write("{oops\n")
    needs = view.snapshot(cfg, NOW)["needs"]
    assert needs["ok"] is False and len(needs["items"]) == 1


def test_missing_folder_is_not_nothing_to_do(cfg, tmp_path):
    for name in ("commitments_file", "decisions_file", "work_file", "quota_ledger"):
        setattr(cfg, name, str(tmp_path / "typo" / "x"))
    cfg.incident_dir = str(tmp_path / "typo" / "incidents")
    snap = view.snapshot(cfg, NOW)
    assert not any(snap[k]["ok"] for k in ("needs", "quota", "work", "promises", "platform"))


def test_no_incident_folder_set_is_unknown(cfg):
    cfg.incident_dir = ""
    assert view.snapshot(cfg, NOW)["platform"]["ok"] is False


def test_no_incident_yet_is_a_healthy_laptop(cfg, tmp_path):
    cfg.incident_dir = str(tmp_path / "not-made-yet")  # doctor makes it with the first one
    assert view.snapshot(cfg, NOW)["platform"] == {
        "ok": True,
        "items": [{"text": "還沒有故障紀錄"}],
        "more": 0,
    }


def test_lines_the_readers_skip_are_said(cfg):
    CommitmentStore(cfg.commitments_file)._append({"op": "typo", "id": "C1"})
    with open(Path(cfg.incident_dir) / "2026-12.jsonl", "w", encoding="utf-8") as fh:
        fh.write('{"id": "i", "started_at": "yesterday"}\n')
    snap = view.snapshot(cfg, NOW)
    assert snap["promises"]["ok"] is False and snap["platform"]["ok"] is False


# --- it only looks ----------------------------------------------------------------------


def _files(folder: Path) -> dict[str, str]:
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*")
        if p.is_file()
    }


def test_looking_changes_no_file(cfg, tmp_path):
    """docs/panel.md, invariant 2."""
    reading(cfg, "chatgpt", "weekly", 38)
    DecisionStore(cfg.decisions_file).add("q", ["a", "b"], 1, NOW)
    CommitmentStore(cfg.commitments_file).add("c", NOW)
    delivered(cfg, tmp_path)
    before = _files(tmp_path)
    view.snapshot(cfg, NOW)
    assert _files(tmp_path) == before


def test_empty_laptop_creates_nothing(cfg, tmp_path):
    snap = view.snapshot(cfg, NOW)
    assert all(snap[k]["ok"] for k in ("needs", "quota", "work", "promises", "platform"))
    assert _files(tmp_path) == {}


# --- who may open it --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "ok"),
    [
        ({"Host": "127.0.0.1:8765"}, True),
        ({"Host": "localhost:8765"}, True),
        ({"Host": "laptop.example.ts.net", "Tailscale-User-Login": OWNER}, True),
        ({"Host": "laptop.example.ts.net", "Tailscale-User-Login": OWNER.upper()}, True),
        ({"Host": "laptop.example.ts.net", "Tailscale-User-Login": "guest@example.com"}, False),
        ({"Host": "laptop.example.ts.net"}, False),  # Funnel, or a tagged device
        ({"Host": "localhost", "X-Forwarded-For": "203.0.113.9"}, False),  # forged Host
        ({"Host": "localhost", "Tailscale-User-Login": ""}, False),
        ({"Host": "evil.example"}, False),  # DNS rebinding
        ({"Host": "evil.example", "Tailscale-User-Login": OWNER}, False),  # and forged
        ({"Host": "x.ts.net.evil.example", "Tailscale-User-Login": OWNER}, False),
        ({"Host": "localhost:8765", "Tailscale-User-Login": OWNER}, False),
        ({}, False),
    ],
)
def test_only_the_owner_gets_in(headers, ok):
    assert server.allowed(headers, OWNER) is ok


def test_without_an_owner_only_the_laptop_itself_gets_in():
    assert server.allowed({"Host": "localhost"}, "")
    assert not server.allowed({"Host": "x.ts.net", "Tailscale-User-Login": ""}, "")
    assert not server.allowed({"Host": "x.ts.net", "Tailscale-User-Login": "a@b.c"}, "")


@pytest.fixture
def site(cfg):
    srv = server.make(cfg, 0, clock=lambda: NOW)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def ask(path, method="GET", **headers):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        conn.request(method, path, headers=headers)
        res = conn.getresponse()
        body = res.read()
        conn.close()
        return res, body

    ask.server = srv
    yield ask
    srv.shutdown()
    srv.server_close()


def test_site_listens_on_the_laptop_only(site):
    assert site.server.server_address[0] == "127.0.0.1"


def test_state_is_never_cached_and_pages_run_only_our_code(site):
    res, body = site("/api/state")
    assert res.status == 200 and json.loads(body)["at"] == NOW.isoformat()
    assert res.getheader("Cache-Control") == "no-store"
    res, _ = site("/")
    csp = res.getheader("Content-Security-Policy")
    assert "default-src 'none'" in csp and "script-src 'self'" in csp
    assert "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert res.getheader("X-Content-Type-Options") == "nosniff"


def test_strangers_get_no_data_from_any_path(site):
    res, body = site("/api/state", Host="x.ts.net")
    assert res.status == 403 and b"needs" not in body


def test_the_empty_page_opens_for_anyone_so_a_refused_phone_can_forget(site, cfg):
    """The page holds no data. It has to run to delete the copy kept on the phone."""
    DecisionStore(cfg.decisions_file).add("MARK", ["a", "b"], 1, NOW)
    for path in server.FILES:
        res, body = site(path, Host="x.ts.net")
        assert res.status == 200 and b"MARK" not in body


def test_offline_copy_of_the_page_is_named_after_its_content(site, monkeypatch, tmp_path):
    _, one = site("/sw.js")
    shutil.copytree(server.STATIC, tmp_path / "static")
    (tmp_path / "static" / "model.js").write_text("// changed", encoding="utf-8")
    monkeypatch.setattr(server, "STATIC", tmp_path / "static")
    _, two = site("/sw.js")
    assert b"__VERSION__" not in one and one != two


def test_a_broken_character_does_not_blank_the_page(site, cfg):
    with open(cfg.commitments_file, "w", encoding="utf-8") as fh:
        fh.write('{"op": "add", "id": "C1", "text": "x\\ud83d"}\n')
    res, body = site("/api/state")
    assert res.status == 200 and len(json.loads(body)["promises"]["items"]) == 1


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_there_is_nothing_to_write_to(site, method):
    assert site("/api/state", method)[0].status in (405, 501)


@pytest.mark.parametrize(
    "path", ["/../server.py", "/%2e%2e/server.py", "/server.py", "/static/app.js", "//etc/passwd"]
)
def test_only_listed_files_are_served(site, path):
    assert site(path)[0].status == 404


def test_a_crash_says_nothing_about_the_inside(site, monkeypatch):
    def boom(*_):
        raise RuntimeError("C:/secret/path")

    monkeypatch.setattr(view, "snapshot", boom)
    res, body = site("/api/state")
    assert res.status == 500 and b"secret" not in body


def test_every_file_the_pages_name_is_served(site):
    _, html = site("/")
    _, manifest = site("/manifest.webmanifest")
    names = re.findall(r'(?:href|src)="([\w./-]+)"', html.decode())
    names += [i["src"] for i in json.loads(manifest)["icons"]]
    _, sw = site("/sw.js")
    names += json.loads(re.search(r"const SHELL = (\[.*?\]);", sw.decode(), re.S).group(1))
    assert len(names) > 5
    for name in names:
        assert site("/" + name.removeprefix("./"))[0].status == 200, name


# --- settings ---------------------------------------------------------------------------


def test_settings_section_is_read_and_typos_are_refused(tmp_path):
    path = tmp_path / "secretary.toml"
    path.write_text('[panel]\npanel_port = 9000\npanel_owner_login = "a@b.c"\n', encoding="utf-8")
    cfg = load_config(path)
    assert (cfg.panel_port, cfg.panel_owner_login) == (9000, "a@b.c")
    path.write_text("[panel]\nport = 9000\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"panel\.port"):
        load_config(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("panel_port", "8765"),
        ("panel_port", 99999),
        ("panel_port", True),
        ("panel_owner_login", ["a"]),
        ("timezone", "Taipei"),
        ("ntfy_click", 5),
    ],
)
def test_wrong_settings_are_refused_in_words(field, value):
    cfg = SecretaryConfig()
    setattr(cfg, field, value)
    with pytest.raises(ValueError, match=field):
        server.check(cfg)


def test_it_does_not_start_without_settings(monkeypatch, capsys):
    from ai_workbench.panel.__main__ import main

    monkeypatch.delenv("AI_WORKBENCH_SECRETARY_CONFIG", raising=False)
    assert main([]) == 1 and "--config" in capsys.readouterr().err


def test_chat_link_must_be_a_web_address(cfg):
    cfg.ntfy_click = "javascript:alert(1)"
    assert view.snapshot(cfg, NOW)["chat_url"] == ""
    cfg.ntfy_click = "https://laptop.example/"
    assert view.snapshot(cfg, NOW)["chat_url"] == "https://laptop.example/"


def test_names_follow_the_persona(cfg):
    cfg.theme, cfg.owner_title = "manor", "主人"
    snap = view.snapshot(cfg, NOW)
    assert (snap["chief"], snap["owner"]) == ("執事", "主人")


# --- the page itself --------------------------------------------------------------------


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_page_rules():
    r = subprocess.run(
        [NODE, "--test", str(ROOT / "tests" / "panel_model.test.mjs")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_page_never_builds_markup_from_data():
    js = (ROOT / "src/ai_workbench/panel/static/app.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(", js)


def test_preview_is_one_file_with_sample_data_only():
    html = preview.page(NOW)
    assert not re.search(r'(?:src|href)="(?!#|data:)', html)
    assert not re.search(r"^\s*(?:import|export)\b", html, re.M)
    assert "示範資料" in html
