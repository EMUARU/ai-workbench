"""The program that speaks for the owner's characters (#63), with a pretend model: the real
one needs a graphics card and is tried by hand."""

import base64
import contextlib
import http.client
import importlib.util
import io
import json
import sys
import threading
import wave
import weakref
from pathlib import Path
from types import SimpleNamespace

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

    def unload(self):
        self.did.append("unload")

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


class Weights:
    """The library's model as far as moving goes. ``full`` is a graphics card without room."""

    def __init__(self):
        self.device, self.at, self.full = "cpu", "cpu", ""
        self.config = SimpleNamespace(device="cpu", max_length=8)
        self.base_lm, self.residual_lm = self._part(), self._part()

    def _part(self):
        part = SimpleNamespace(cache="cpu", parameters=lambda: iter([SimpleNamespace(dtype=1)]))

        def setup_cache(_n, length, device, _dtype):
            assert length == voice_server.LENGTH
            if device == "cuda" and self.full == "cache":
                raise MemoryError
            part.cache = device

        part.setup_cache = setup_cache
        return part

    def to(self, device):
        self.at = "some of it"
        if device == "cuda" and self.full == "weights":
            raise MemoryError
        self.at = device

    def where(self):
        return {
            self.device,
            self.config.device,
            self.at,
            self.base_lm.cache,
            self.residual_lm.cache,
        }


@pytest.fixture
def card(monkeypatch):
    cuda = SimpleNamespace(is_available=lambda: True, emptied=0)
    cuda.empty_cache = lambda: setattr(cuda, "emptied", cuda.emptied + 1)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    return cuda


@pytest.mark.parametrize("full", ["weights", "cache"])
def test_63_a_full_graphics_card_leaves_nothing_there_and_the_next_try_works(card, full):
    model = voice_server.VoxCPM("m", 10)
    model._tts = tts = Weights()
    tts.full = full
    with pytest.raises(RuntimeError, match="MemoryError"):
        model.wake()
    assert tts.where() == {"cpu"} and card.emptied == 1
    tts.full = ""
    model.wake()
    assert tts.where() == {"cuda"}
    model.sleep()
    assert tts.where() == {"cpu"} and card.emptied == 2


def test_63_a_failed_first_load_gives_the_memory_back(card, monkeypatch, tmp_path):
    def fails(*_, **__):
        raise MemoryError

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=fails))
    library = SimpleNamespace(VoxCPM=SimpleNamespace(from_pretrained=fails))
    monkeypatch.setitem(sys.modules, "voxcpm", library)
    with pytest.raises(RuntimeError):
        voice_server.VoxCPM(str(tmp_path), 10).wake()
    assert card.emptied == 1


def test_63_it_counts_as_asleep_from_the_moment_it_starts_to_leave(server, clock):
    server.speaker.asleep = False
    seen = []
    server.model.sleep = lambda: seen.append(server.speaker.asleep)
    clock[0] += 1000
    server.speaker.rest()
    assert seen == [True]


@pytest.fixture
def resting(clock):
    """A speaker that has just spoken, and whether the computer is short of memory."""
    short = [False]
    speaker = voice_server.Speaker(Model(), 300, lambda: clock[0], 1800, lambda: short[0])
    speaker.say("好。")
    speaker._model.did.clear()
    return speaker, speaker._model.did, short


def test_63_after_a_long_rest_it_gives_the_memory_back_once(resting, clock):
    speaker, did, _ = resting
    for wait, want in ((300, ["sleep"]), (1499, ["sleep"]), (1, ["sleep", "unload"]), (999, None)):
        clock[0] += wait
        speaker.rest()
        assert did == (want or ["sleep", "unload"])
    speaker.say("好。")
    assert did[2] == "wake"


def test_63_it_leaves_at_once_when_the_computer_runs_short_of_memory(resting, clock):
    speaker, did, short = resting
    short[0] = True
    speaker.rest()
    assert did == []  # somebody is listening
    short[0] = False
    clock[0] += 300
    speaker.rest()
    short[0] = True
    speaker.rest()
    speaker.rest()
    assert did == ["sleep", "unload"] and speaker.asleep


def test_63_when_short_of_memory_it_does_not_move_there_first(resting, clock):
    speaker, did, short = resting
    short[0] = True
    clock[0] += 300
    speaker.rest()
    assert did == ["unload"] and speaker.asleep


def test_63_without_enough_memory_it_is_not_loaded_but_still_woken(card, monkeypatch):
    monkeypatch.setattr(voice_server, "free_ram_mb", lambda: 9_999)
    model = voice_server.VoxCPM("m", 10, 10_000)
    with pytest.raises(voice_server.NoRoom):
        model.wake()
    model._tts = Weights()  # it is there already
    model.wake()
    assert model._tts.where() == {"cuda"}


def test_63_nothing_holds_the_model_after_it_is_unloaded(card):
    model = voice_server.VoxCPM("m", 10)
    model._tts = tts = Weights()
    model._parts, model._ready["a"] = [voice_server.Recorded(tts.where, None)], {"a": tts}
    gone = weakref.ref(tts)
    del tts
    model.unload()
    assert gone() is None and card.emptied == 1


def test_63_giving_memory_back_does_not_first_read_the_library(monkeypatch):
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    voice_server.VoxCPM("m", 10).unload()
    assert "torch" not in sys.modules


@pytest.mark.parametrize(("free", "loads", "stays"), [(10_000, True, True), (3_999, False, False)])
def test_63_the_limits_of_the_program_reach_where_they_belong(monkeypatch, free, loads, stays):
    made = []
    done = SimpleNamespace(serve_forever=lambda: None)
    monkeypatch.setattr(voice_server, "serve", lambda speaker, _port: made.append(speaker) or done)
    monkeypatch.setattr(voice_server, "_rests", lambda _speaker: None)
    monkeypatch.setattr(voice_server, "free_ram_mb", lambda: free)
    monkeypatch.setattr(sys, "argv", ["voice_server.py"])
    voice_server.main()
    speaker = made[0]
    assert (speaker._idle_s, speaker._unload_s, speaker._short()) == (300, 1800, not stays)
    assert (free >= speaker._model._load_mb) == loads


def test_63_the_free_memory_of_this_computer_is_known():
    assert 0 < voice_server.free_ram_mb() < 100_000_000


class Bits:
    """A tensor on the graphics card, as far as ``Recorded`` looks."""

    dtype, is_cuda = "f", True

    def __init__(self, value, shape=(1, 1)):
        self.value, self.shape = value, shape

    def clone(self):
        return Bits(self.value, self.shape)

    def copy_(self, other):
        self.value = other.value


@pytest.fixture
def graphs(monkeypatch):
    """CUDA graphs: work inside ``graph`` is noted and only done by ``replay``."""
    made = []

    class Graph:
        def replay(self):
            self.replays = getattr(self, "replays", 0) + 1
            self.work()

    @contextlib.contextmanager
    def record(graph):
        made.append(graph)
        yield

    cuda = SimpleNamespace(CUDAGraph=Graph, graph=record)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda))
    return made


def _doubles(graphs, ran):
    def run(x, by=2):
        ran.append(x.value)
        out = Bits(x.value * by, x.shape)
        if graphs:
            graphs[-1].work = lambda: setattr(out, "value", x.value * by)
        return out

    return run


def test_63_recorded_work_gives_what_the_model_gives_for_new_inputs(graphs):
    ran = []
    part = voice_server.Recorded(_doubles(graphs, ran), lambda x: x.shape[1] == 1)
    first, second = part(Bits(3)), part(Bits(5))
    assert (first.value, second.value) == (6, 10)  # the first is not overwritten
    assert ran == [3, 3] and len(graphs) == 1  # once to warm up, once to record
    assert part(Bits(5), by=3).value == 15 and len(graphs) == 2
    assert part(Bits(5, (2, 1)), by=3).value == 15 and len(graphs) == 3


def test_63_work_that_changes_its_size_or_runs_elsewhere_is_not_recorded(graphs):
    part = voice_server.Recorded(_doubles(graphs, []), lambda x: x.shape[1] == 1)
    assert part(Bits(3, (1, 9))).value == 6
    elsewhere = Bits(4)
    elsewhere.is_cuda = False
    assert part(elsewhere).value == 8
    assert graphs == []


def test_63_the_recording_is_forgotten_when_the_weights_move(card):
    model = voice_server.VoxCPM("m", 10)
    model._tts, seen = Weights(), []
    model._parts = [SimpleNamespace(forget=lambda: seen.append(model._tts.at))]
    model.wake()
    model.sleep()
    assert seen == ["cpu", "cuda"]


def test_63_when_the_card_cannot_record_it_still_speaks(graphs, monkeypatch):
    def refuses():
        raise RuntimeError

    monkeypatch.setattr(sys.modules["torch"].cuda, "CUDAGraph", refuses)
    part = voice_server.Recorded(lambda x: Bits(x.value * 2), lambda x: True)
    assert [part(Bits(n)).value for n in (3, 5)] == [6, 10]


def test_63_the_library_still_gets_its_answers_after_the_change(graphs):
    """Called the way ``voxcpm`` 2.0.3 calls them."""

    class Decoder:
        def solve_euler(self, x, t_span, mu, cond, cfg_value=1.0, use_cfg_zero_star=True):
            assert (t_span.value, mu.value, cond.value, use_cfg_zero_star) == (2, 3, 4, True)
            out = Bits(x.value * cfg_value)
            if graphs:
                graphs[-1].work = lambda: setattr(out, "value", x.value * cfg_value)
            return out

    def part(*x):
        return _doubles(graphs, [])(x[0])

    tts = SimpleNamespace(
        feat_decoder=Decoder(),
        feat_encoder=SimpleNamespace(forward=part),
        base_lm=SimpleNamespace(forward_step=part),
        residual_lm=SimpleNamespace(forward_step=part),
    )
    assert len(voice_server.faster(tts)) == 4
    for n in (5, 7):
        got = tts.feat_decoder.solve_euler(
            x=Bits(n),
            t_span=Bits(2),
            mu=Bits(3),
            cond=Bits(4),
            cfg_value=2.0,
            use_cfg_zero_star=True,
        )
        assert got.value == n * 2
    for run in (tts.feat_encoder.forward, tts.base_lm.forward_step, tts.residual_lm.forward_step):
        assert run(Bits(4)).value == 8


@pytest.mark.parametrize(("steps", "fits"), [(200, True), (201, False)])
def test_63_recordings_that_leave_no_room_are_refused_in_words(steps, fits):
    model = voice_server.VoxCPM("m", 10)
    made = {"ref_audio_feat": [0] * steps, "audio_feat": [0] * 200}
    model._tts = SimpleNamespace(build_prompt_cache=lambda **_: made)
    if fits:
        assert model._voice(WAV, "早安", b"") is made
    else:
        with pytest.raises(voice_server.Bad, match="too long"):
            model._voice(WAV, "早安", b"")
