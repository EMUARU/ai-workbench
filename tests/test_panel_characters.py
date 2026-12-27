"""The owner's own voices (#63): a program on this computer that is not always there."""

import base64
import contextlib
import json
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ai_workbench.panel import characters, chat, view
from ai_workbench.secretary.config import SecretaryConfig, load_config

WAV = b"RIFF1234WAVE"
FILE = """
[[character]]
id = "girl"
name = "美少女"
sound = "girl.wav"
how = "像跟好朋友聊天（輕鬆）"
how_ja = "友達と話すように"
seed = 5

[[character]]
id = "sister"
name = "姐姐"
sound = "sister.wav"
"""


@pytest.fixture
def folder(tmp_path):
    (tmp_path / characters.FILE).write_text(FILE, encoding="utf-8")
    for name in ("girl", "sister"):
        (tmp_path / f"{name}.wav").write_bytes(name.encode())
    return tmp_path


class Program(ThreadingHTTPServer):
    """llama-server as far as the panel knows it."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Answers)
        self.one = contextlib.nullcontext()
        self.asleep, self.asked, self.sound, self.slow, self.status = False, [], WAV, 0.0, 200


class _Answers(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, status, data):
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, json.dumps({"is_sleeping": self.server.asleep}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append((self.path, body))
        with self.server.one:
            time.sleep(self.server.slow)
        self.server.asleep = False
        self._send(self.server.status, self.server.sound)


@pytest.fixture
def program(monkeypatch):
    monkeypatch.setattr(characters, "_rests_until", 0.0)
    monkeypatch.setattr(characters.shutil, "which", lambda _: None)
    server = Program()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def cfg(folder, program):
    return SecretaryConfig(
        panel_chat=True,
        panel_characters=str(folder),
        panel_characters_port=program.server_address[1],
    )


def _until(true):
    ends = time.monotonic() + 5
    while not true():
        assert time.monotonic() < ends
        time.sleep(0.01)


def test_63_a_sentence_is_read_by_the_chosen_character(cfg, program):
    got = chat.aloud(cfg, {"text": "早安！", "voice": "own-girl"})
    assert base64.b64decode(got["sound"]) == WAV
    assert program.asked == [
        (
            "/tts",
            {
                "input": "(像跟好朋友聊天 輕鬆)早安！",
                "speaker_ref_b64": base64.b64encode(b"girl").decode(),
                "seed": 5,
            },
        )
    ]


def test_63_japanese_gets_its_own_description(cfg, program):
    characters.say(cfg, "own-girl", "おはよう")
    characters.say(cfg, "own-sister", "おはよう")
    assert [b["input"] for _, b in program.asked] == ["(友達と話すように)おはよう", "おはよう"]


def test_63_words_in_brackets_are_read_and_not_taken_for_a_description(cfg, program):
    characters.say(cfg, "own-sister", "（急）先看這個")
    assert program.asked[0][1]["input"] == "急，先看這個"


def test_63_the_page_gets_names_only(cfg, folder):
    assert characters.names(cfg) == {"own-girl": "美少女", "own-sister": "姐姐"}
    (folder / characters.FILE).write_text("[[", encoding="utf-8")
    assert characters.names(cfg) == {}  # the page goes on without them


def test_63_the_snapshot_offers_them(cfg, folder, tmp_path):
    from datetime import UTC, datetime

    got = view.snapshot(cfg, datetime.now(UTC))
    assert got["speaker"] and not got["microsoft"]
    assert got["characters"] == {"own-girl": "美少女", "own-sister": "姐姐"}
    assert got["voice_credit"] == ""
    assert str(folder) not in json.dumps(got["characters"])


class _Gateway:
    calls: list = []

    def __init__(self, *_, **kw):
        self.kw = kw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def call(self, method, params):
        self.calls.append((method, params, self.kw["wait_s"]))
        return {"provider": "microsoft", "audioPath": _Gateway.file}


@pytest.fixture
def microsoft(monkeypatch, tmp_path):
    file = tmp_path / "ms.mp3"
    file.write_bytes(b"ID3")
    _Gateway.calls, _Gateway.file = [], str(file)
    monkeypatch.setattr(chat, "_gateway", _Gateway)
    return _Gateway


@pytest.mark.parametrize("wrong", ["asleep", "slow", "status", "sound", "gone"])
def test_63_when_the_character_cannot_speak_the_other_voice_does(
    cfg, program, microsoft, monkeypatch, wrong
):
    cfg = replace(cfg, panel_speaker="microsoft")
    monkeypatch.setattr(characters, "WAIT_S", 0.3)
    if wrong == "asleep":
        program.asleep = True
        monkeypatch.setattr(characters, "wake", lambda *_: None)
    elif wrong == "slow":
        program.slow = 1.0
    elif wrong == "status":
        program.status = 500
    elif wrong == "sound":
        program.sound = b"{}"
    else:
        cfg = replace(cfg, panel_characters_port=1)
    asked = {"text": "早安", "voice": "own-girl"}
    assert base64.b64decode(chat.aloud(cfg, asked)["sound"]) == b"ID3"
    ((_, params, wait_s),) = microsoft.calls
    assert params == {"text": "早安", "provider": "microsoft", "voiceId": chat.OWN_ELSE}
    assert wait_s <= chat.ALOUD_WAIT_S
    before = len(program.asked)
    chat.aloud(cfg, asked)  # the next sentence does not change the voice again, nor wait
    assert len(program.asked) == before and len(microsoft.calls) == 2


def test_63_a_sentence_that_waits_for_the_one_before_is_not_too_slow(cfg, program, monkeypatch):
    monkeypatch.setattr(characters, "WAIT_S", 0.7)
    program.slow = 0.4
    program.one = threading.Lock()  # as with -np 1
    got = []
    ask = lambda: got.append(characters.say(cfg, "own-girl", "早安"))  # noqa: E731
    both = [threading.Thread(target=ask) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert got == [WAV, WAV]


def test_63_an_unused_port_setting_stops_nobody(cfg, tmp_path):
    used = replace(cfg, openclaw_config=str(tmp_path / "openclaw.json"), panel_port=8768)
    chat.check(replace(used, panel_characters="", panel_characters_port=8768))
    with pytest.raises(ValueError, match="panel_characters_port"):
        chat.check(replace(used, panel_characters_port=8768))


def test_63_without_another_voice_the_phone_reads(cfg, program):
    program.status = 500
    with pytest.raises(chat.ChatError, match="mute"):
        chat.aloud(cfg, {"text": "早安", "voice": "own-girl"})


def test_63_it_wakes_while_the_answer_is_written_and_then_speaks(cfg, program):
    program.asleep = True
    assert chat.wake(cfg, {"voice": "own-girl"}) == {"ok": True}
    _until(lambda: not program.asleep and not characters._waking.locked())
    assert characters.say(cfg, "own-girl", "早安") == WAV


def test_63_waking_up_ends_the_rest(cfg, program):
    program.asleep = True
    with pytest.raises(characters.Unready):
        characters.say(cfg, "own-girl", "早安")
    _until(lambda: not program.asleep and not characters._waking.locked())
    assert characters.say(cfg, "own-girl", "早安") == WAV


@pytest.mark.parametrize(("free", "wakes"), [("5499", False), ("5500", True), ("x", False)])
def test_63_it_is_not_woken_while_a_game_has_the_graphics_card(
    cfg, program, monkeypatch, free, wakes
):
    program.asleep = True
    monkeypatch.setattr(characters.shutil, "which", lambda _: "nvidia-smi")
    done = type("Done", (), {"stdout": free + "\n"})
    monkeypatch.setattr(characters.subprocess, "run", lambda *_, **__: done)
    chat.wake(cfg, {"voice": "own-girl"})
    _until(lambda: not characters._waking.locked())
    assert bool(program.asked) is wakes


def test_63_an_awake_program_is_not_asked_for_nothing(cfg, program):
    chat.wake(cfg, {"voice": "own-girl"})
    _until(lambda: not characters._waking.locked())
    assert program.asked == []


@pytest.mark.parametrize("body", [None, {}, {"voice": 1}, {"voice": "own-../x"}, {"voice": []}])
def test_63_odd_requests_do_nothing(cfg, program, body):
    assert chat.wake(cfg, body) == {"ok": True}
    assert program.asked == []


@pytest.mark.parametrize(
    ("old", "new", "word"),
    [
        ('id = "sister"', 'id = "girl"', "一樣"),
        ('id = "girl"', 'id = "../x"', "id"),
        ('sound = "girl.wav"', 'sound = "../girl.wav"', "sound"),
        ('sound = "girl.wav"', 'sound = "gone.wav"', "sound"),
        ('name = "美少女"', 'name = ""', "name"),
        ('name = "美少女"', "name = 1", "id"),
        ("seed = 5", "seed = true", "seed"),
        ("[[character]]", "[[someone]]", "character"),
        ('name = "美少女"', "name = ", "寫錯"),
    ],
)
def test_63_a_mistake_in_the_file_is_said(cfg, folder, old, new, word):
    (folder / characters.FILE).write_text(FILE.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError, match=word):
        chat.check(cfg)


@pytest.mark.parametrize(
    "change",
    [
        {"panel_characters": True},
        {"panel_characters": "/nowhere"},
        {"panel_chat": False},
        {"panel_characters_port": 80},
        {"panel_characters_port": 8765},
        {"panel_characters_port": "8768"},
        {"panel_characters_free_mb": -1},
    ],
)
def test_63_settings_that_cannot_work_are_said(cfg, change):
    with pytest.raises(ValueError, match="panel_characters"):
        chat.check(replace(cfg, **change))


def test_63_the_folder_counts_from_the_settings_file(tmp_path):
    file = tmp_path / "secretary.toml"
    file.write_text('[panel]\npanel_characters = "voices"\n', encoding="utf-8")
    assert load_config(file).panel_characters == str(tmp_path / "voices")


@pytest.mark.parametrize(
    ("more", "word"),
    [
        ('said_ja = "はい"', "sound_ja"),
        ('timbre_ja = "girl.wav"', "sound_ja"),
        ('timbre = "girl.wav"', "said"),
        ('said = "好"\ntimbre = "gone.wav"', "timbre"),
        ('sound_ja = "../girl.wav"', "sound_ja"),
        (f'said = "{"好" * 601}"', "said"),
    ],
)
def test_63_a_mistake_in_a_continued_recording_is_said(cfg, folder, more, word):
    (folder / characters.FILE).write_text(FILE + more + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=word):
        characters.load(cfg)


def test_63_a_continued_recording_needs_no_description(cfg, folder, program):
    (folder / characters.FILE).write_text(
        FILE + 'how = "慢慢說"\nsaid = "早安。"\nsound_ja = "girl.wav"\n', encoding="utf-8"
    )
    characters.say(cfg, "own-sister", "好")
    characters.say(cfg, "own-sister", "はい")
    zh, ja = (body for _, body in program.asked)
    assert (zh["input"], zh["speaker_ref_text"]) == ("好", "早安。")
    assert ja["input"] == "はい" and "speaker_ref_text" not in ja
    assert base64.b64decode(ja["speaker_ref_b64"]) == b"girl"


def test_63_whose_recordings_they_are_is_shown(cfg, folder):
    file = folder / characters.FILE
    file.write_text('credit = "某某（https://example.com/）"\n' + FILE, encoding="utf-8")
    assert characters.credit(cfg) == "某某（https://example.com/）"
    assert characters.credit(replace(cfg, panel_characters="")) == ""
    for wrong in ("5", f'"{"好" * 201}"'):
        file.write_text(f"credit = {wrong}\n" + FILE, encoding="utf-8")
        with pytest.raises(ValueError, match="credit"):
            characters.load(cfg)
        assert characters.credit(cfg) == ""
