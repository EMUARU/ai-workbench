"""The program that speaks for the owner's characters (#63), with a pretend model: the real
one needs a graphics card and is tried by hand."""

import base64
import http.client
import importlib.util
import io
import json
import threading
import wave
from pathlib import Path

import pytest

from ai_workbench.panel import characters
from ai_workbench.secretary.config import SecretaryConfig

_spec = importlib.util.spec_from_file_location(
    "voice_server", Path(__file__).parents[1] / "scripts" / "voice_server.py"
)
voice_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(voice_server)
WAV = b"RIFF1234WAVE"
REF = base64.b64encode(WAV).decode()


class Model:
    def __init__(self):
        self.did, self.fails = [], None

    def wake(self):
        self.did.append("wake")

    def sleep(self):
        self.did.append("sleep")

    def say(self, *asked):
        if self.fails:
            raise self.fails
        self.did.append(asked)
        return voice_server.wav(b"\0\0" * 480, 48_000)


@pytest.fixture
def clock():
    return [100.0]


@pytest.fixture
def server(clock):
    speaker = voice_server.Speaker(Model(), 300, lambda: clock[0])
    s = voice_server.serve(speaker, 0)
    s.model = speaker._model
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def _ask(server, method="POST", path="/tts", body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body else None
    conn.request(method, path, data, headers)
    res = conn.getresponse()
    return res.status, res.read()


def test_63_the_panel_and_the_program_understand_each_other(server, tmp_path, monkeypatch):
    monkeypatch.setattr(characters, "_rests_until", 0.0)
    (tmp_path / "zh.wav").write_bytes(WAV)
    (tmp_path / "ja.wav").write_bytes(WAV + b"ja")
    (tmp_path / characters.FILE).write_text(
        '[[character]]\nid = "girl"\nname = "美少女"\nseed = 3\nsound = "zh.wav"\nsaid = "早安。"\n'
        'timbre = "ja.wav"\nsound_ja = "ja.wav"\nsaid_ja = "おはよう。"\n',
        encoding="utf-8",
    )
    cfg = SecretaryConfig(
        panel_chat=True,
        panel_characters=str(tmp_path),
        panel_characters_port=server.server_address[1],
    )
    server.speaker.asleep = False
    for text in ("你好", "はい"):
        with wave.open(io.BytesIO(characters.say(cfg, "own-girl", text))) as sound:
            assert (sound.getframerate(), sound.getnframes()) == (48_000, 480)
    assert server.model.did == [
        ("你好", WAV, "早安。", WAV + b"ja", 3),
        ("はい", WAV + b"ja", "おはよう。", b"", 3),
    ]


def test_63_it_leaves_the_graphics_card_when_nobody_asks(server, clock):
    assert json.loads(_ask(server, "GET", "/props")[1]) == {"is_sleeping": True}
    assert _ask(server, body={"input": "好。", "speaker_ref_b64": REF})[0] == 200
    assert json.loads(_ask(server, "GET", "/props")[1]) == {"is_sleeping": False}
    clock[0] += 299
    server.speaker.rest()
    assert server.model.did[0] == "wake" and "sleep" not in server.model.did
    clock[0] += 1
    server.speaker.rest()
    server.speaker.rest()
    assert server.model.did.count("sleep") == 1 and server.speaker.asleep


def test_63_it_does_not_rest_in_the_middle_of_a_sentence(server, clock):
    server.speaker.asleep = False
    clock[0] += 1000
    with server.speaker._one:
        server.speaker.rest()
    assert not server.speaker.asleep


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        b"[]",
        b"[" * 100_000,
        {"input": "", "speaker_ref_b64": REF},
        {"input": "好" * 401, "speaker_ref_b64": REF},
        {"input": ["好"], "speaker_ref_b64": REF},
        {"input": "好"},
        {"input": "好", "speaker_ref_b64": 5},
        {"input": "好", "speaker_ref_b64": "é"},
        {"input": "好", "speaker_ref_b64": base64.b64encode(b"ID3").decode()},
        {"input": "好", "speaker_ref_b64": REF, "timbre_ref_b64": "x"},
        {"input": "好", "speaker_ref_b64": REF, "speaker_ref_text": 1},
        {"input": "好", "speaker_ref_b64": REF, "seed": True},
        {"input": "好", "speaker_ref_b64": REF, "seed": -1},
    ],
)
def test_63_odd_requests_are_refused(server, body):
    assert _ask(server, body=body)[0] == 400
    assert server.model.did == []


def test_63_a_web_page_cannot_make_it_speak(server):
    body = {"input": "好", "speaker_ref_b64": REF}
    assert _ask(server, body=body, Origin="https://example.com")[0] == 403
    assert _ask(server, body=body, Host="example.com")[0] == 403
    assert _ask(server, "GET", "/props", Host="example.com")[0] == 403
    assert server.model.did == []


def test_63_after_a_failure_it_goes_on_and_says_nothing_private(server, capsys):
    body = {"input": "祕密", "speaker_ref_b64": REF}
    server.model.fails = RuntimeError("祕密")
    status, said = _ask(server, body=body)
    assert status == 500 and "祕密" not in said.decode()
    server.model.fails = None
    assert _ask(server, body=body)[0] == 200
    assert "祕密" not in capsys.readouterr().err


def test_63_it_takes_only_what_it_knows(server):
    assert _ask(server, "GET", "/other")[0] == 404
    assert _ask(server, path="/other", body={"a": 1})[0] == 404
    assert _ask(server, **{"Content-Length": str(voice_server.MAX_BODY + 1)})[0] == 413
