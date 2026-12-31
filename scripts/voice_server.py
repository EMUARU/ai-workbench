"""Speaks for ``panel_characters`` with the full VoxCPM2 on this computer's graphics card (#63).

It needs its own Python (docs/panel.md): ``torch`` and ``voxcpm`` are no dependencies of
ai-workbench. The panel talks to it as to llama.cpp's ``llama-server``: ``GET /props`` and
``POST /tts``. What it adds is continuing a recording whose words are known
(``speaker_ref_text``), which keeps the accent of that recording.

    python voice_server.py --model openbmb/VoxCPM2 --port 8768

The first sentence reads the model from the disk. After ``--sleep-idle-seconds`` without a
sentence it leaves the graphics card and waits in ordinary memory, which it gives back after
``--unload-idle-seconds``, or as soon as the computer runs short of it.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import contextlib
import ctypes
import gc
import hashlib
import io
import json
import re
import sys
import tempfile
import threading
import time
import wave
from collections import OrderedDict
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REVISION = "7936080b41163874f38610f46f438e2c0757f9fd"  # of openbmb/VoxCPM2
MAX_BODY = 18_000_000  # two recordings of 6 MB as base64
MAX_TEXT = 400
MAX_WORDS = 1000  # of what a recording says
MAX_S = 20.0  # the panel has long given up on the sentence
LENGTH = 1536  # steps of memory: two recordings of 30 s with their words, and a long sentence
MAX_PREP = 400  # of these for the recordings: 64 s
KEPT = 12  # recordings that need not be prepared again
_LOCAL = re.compile(r"(127\.0\.0\.1|localhost)(:\d+)?")


class Bad(Exception):
    """The request is wrong. The text goes back to the caller."""


class NoRoom(Exception):
    """The computer's memory is needed for something else, such as a game."""


class _Status(ctypes.Structure):  # MEMORYSTATUSEX
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64)
        for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "more")
    ]


def free_ram_mb() -> float:
    """What programs can still use. Where nobody knows: enough."""
    if sys.platform == "win32":
        status = _Status(size=ctypes.sizeof(_Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.free / 2**20
        return float("inf")
    try:
        found = re.search(r"MemAvailable:\s+(\d+) kB", Path("/proc/meminfo").read_text())
    except OSError:
        found = None
    return int(found[1]) / 1024 if found else float("inf")


class Recorded:
    """One part of the model, sent to the graphics card as a whole.

    Python hands over hundreds of small jobs for each bit of sound, and the card waits for
    them most of the time. A CUDA graph is a recording of these jobs that is started at once.
    It only works for inputs of the same shapes and while the weights stay where they are.
    """

    def __init__(self, run: Callable, fits: Callable[..., bool]) -> None:
        self._run, self._fits, self._fails = run, fits, False
        self.forget()

    def forget(self) -> None:
        self._graph = self._shapes = self._in = self._out = None

    def __call__(self, *inputs, **fixed):
        import torch

        if self._fails or not inputs[0].is_cuda or not self._fits(*inputs):
            return self._run(*inputs, **fixed)
        shapes = ([(i.shape, i.dtype) for i in inputs], fixed)
        if self._shapes != shapes:
            self.forget()
            held = [i.clone() for i in inputs]
            self._run(*held, **fixed)  # what is only set up once must not be recorded
            try:
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    out = self._run(*held, **fixed)
            except RuntimeError as exc:  # slower, but it speaks
                print(f"voice: not recorded: {type(exc).__name__}", file=sys.stderr, flush=True)
                self._fails = True
                return self._run(*inputs, **fixed)
            self._graph, self._in, self._out, self._shapes = graph, held, out, shapes
        for held, new in zip(self._in, inputs, strict=True):
            held.copy_(new)
        self._graph.replay()
        return self._out.clone()


def faster(tts) -> list[Recorded]:
    """Speeds up the library's model without changing what it computes."""
    decoder, one = tts.feat_decoder, lambda *_: True
    solve, encode = decoder.solve_euler, tts.feat_encoder.forward

    def euler(x, t_span, mu, cond, cfg_value, use_cfg_zero_star):
        return solve(x, t_span, mu, cond, cfg_value, use_cfg_zero_star)

    parts = [Recorded(euler, one), Recorded(encode, lambda x: x.shape[1] == 1)]
    decoder.solve_euler = lambda x, t_span, mu, cond, cfg_value=1.0, use_cfg_zero_star=True: parts[
        0
    ](x, t_span, mu, cond, cfg_value=cfg_value, use_cfg_zero_star=use_cfg_zero_star)
    tts.feat_encoder.forward = parts[1]
    for lm in (tts.base_lm, tts.residual_lm):
        lm.forward_step = part = Recorded(lm.forward_step, one)
        parts.append(part)
    return parts


class VoxCPM:
    """The model. ``torch`` is only needed from here on."""

    def __init__(self, model: str, steps: int, load_mb: float = 0) -> None:
        self._where, self._steps, self._load_mb = model, steps, load_mb
        self._tts, self._parts = None, []
        self._ready: OrderedDict[str, dict] = OrderedDict()

    def wake(self) -> None:
        if self._tts is None and free_ram_mb() < self._load_mb:
            raise NoRoom
        try:
            self._wake()
            return
        except Exception as exc:  # most likely the graphics card is full: leave nothing on it
            why = type(exc).__name__
        self.sleep()  # out here, where the failure no longer holds what it was working on
        raise RuntimeError(why)

    def _wake(self) -> None:
        import torch

        gpu = "cuda" if torch.cuda.is_available() else "cpu"
        if self._tts is not None:
            self._move(gpu)
            return
        from huggingface_hub import snapshot_download
        from voxcpm import VoxCPM as Model

        where = self._where
        if not Path(where).is_dir():
            where = snapshot_download(where, revision=REVISION)
        self._tts = Model.from_pretrained(where, load_denoiser=False, optimize=False).tts_model
        self._parts = faster(self._tts)
        self._memory(gpu)

    def sleep(self) -> None:
        if self._tts is not None:
            self._move("cpu")
        gc.collect()
        torch = sys.modules.get("torch")  # reading it only for this would take memory
        if torch and torch.cuda.is_available():
            torch.cuda.empty_cache()

    def unload(self) -> None:
        self._tts, self._parts = None, []
        self._ready.clear()
        self.sleep()  # with nothing to move: gives the memory back

    def _move(self, device: str) -> None:
        tts = self._tts
        if tts.device == device:
            return
        for part in self._parts:
            part.forget()
        tts.device = None  # until all of it has moved, or a failure would look like success
        tts.to(device)
        self._memory(device)  # .to() leaves it where it was
        tts.device = tts.config.device = device

    def _memory(self, device: str) -> None:
        """The library looks through 8192 steps for every bit of sound, used or not."""
        for lm in (self._tts.base_lm, self._tts.residual_lm):
            lm.setup_cache(1, LENGTH, device, next(lm.parameters()).dtype)

    def say(self, text: str, ref: bytes, words: str, timbre: bytes, seed: int) -> bytes:
        import torch

        text = re.sub(r"\s+", " ", text)  # as the library's own entry does
        voice = self._voice(ref, words, timbre)
        torch.manual_seed(seed)
        ends, parts = time.monotonic() + MAX_S, []
        made = self._tts.generate_with_prompt_cache_streaming(
            target_text=text,
            prompt_cache=voice,
            inference_timesteps=self._steps,
            cfg_value=2.0,
        )
        try:
            for sound, *_ in made:
                parts.append(sound.reshape(-1).float().cpu())
                if time.monotonic() > ends:
                    raise TimeoutError("one sentence took too long")
        finally:
            made.close()
        pcm = (torch.cat(parts).clamp(-1, 1) * 32767).to(torch.int16).numpy().tobytes()
        return wav(pcm, self._tts.sample_rate)

    def _voice(self, ref: bytes, words: str, timbre: bytes) -> dict:
        parts = (ref, words.encode(), timbre)
        key = hashlib.sha256(b"".join(hashlib.sha256(p).digest() for p in parts)).hexdigest()
        if key not in self._ready:
            with tempfile.TemporaryDirectory() as folder:
                files = [Path(folder, f"{n}.wav") for n in ("ref", "timbre")]
                files[0].write_bytes(ref)
                files[1].write_bytes(timbre or ref)
                more = {"prompt_text": words, "prompt_wav_path": str(files[0])} if words else {}
                made = self._tts.build_prompt_cache(reference_wav_path=str(files[1]), **more)
            if sum(len(made[k]) for k in ("ref_audio_feat", "audio_feat") if k in made) > MAX_PREP:
                raise Bad("the recordings are too long: 30 s each at most")
            self._ready[key] = made
            while len(self._ready) > KEPT:
                self._ready.popitem(last=False)
        self._ready.move_to_end(key)
        return self._ready[key]


def wav(pcm: bytes, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    return out.getvalue()


class Speaker:
    """One sentence at a time, and out of the way when nobody asks."""

    def __init__(
        self,
        model,
        idle_s: float,
        now: Callable[[], float] = time.monotonic,
        unload_s: float = float("inf"),
        short: Callable[[], bool] = lambda: False,
    ) -> None:
        self._model, self._idle_s, self._now = model, idle_s, now
        self._unload_s, self._short = unload_s, short
        self._one = threading.Lock()
        self._used = now()
        self.asleep = True
        self._held = False  # ordinary memory, while asleep

    def say(self, *asked) -> bytes:
        with self._one:
            try:
                if self.asleep:
                    self._held = True  # also after a failure: some of it may be there
                    self._model.wake()
                    self.asleep = False
                return self._model.say(*asked)
            finally:
                self._used = self._now()

    def rest(self) -> None:
        """Called now and then."""
        if not self._due() or not self._one.acquire(blocking=False):
            return
        try:
            if due := self._due():
                self.asleep = True  # first: who asks meanwhile must look for room again
                due()
                self._held = due != self._model.unload
        finally:
            self._one.release()

    def _due(self) -> Callable[[], None] | None:
        idle = self._now() - self._used
        if self.asleep and not self._held or idle < self._idle_s:
            return None
        if idle >= self._unload_s or self._short():
            return self._model.unload
        return None if self.asleep else self._model.sleep


def asked(body: bytes) -> tuple[str, bytes, str, bytes, int]:
    """What ``Speaker.say`` takes, or ``Bad``."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise Bad("not JSON") from None
    if not isinstance(data, dict):
        raise Bad("not an object")
    text, words = data.get("input"), data.get("speaker_ref_text", "")
    if not isinstance(text, str) or not 0 < len(text.strip()) <= MAX_TEXT:
        raise Bad("input")
    if not isinstance(words, str) or len(words) > MAX_WORDS:
        raise Bad("speaker_ref_text")
    seed = data.get("seed", 1)
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise Bad("seed")
    ref = _sound(data, "speaker_ref_b64")
    timbre = _sound(data, "timbre_ref_b64") if data.get("timbre_ref_b64") else b""
    return text.strip(), ref, words.strip(), timbre, seed


def _sound(data: dict, key: str) -> bytes:
    try:
        sound = base64.b64decode(data.get(key), validate=True)
    except (TypeError, ValueError, binascii.Error):
        raise Bad(key) from None
    if sound[:4] != b"RIFF":
        raise Bad(f"{key}: not a wav file")
    return sound


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *_: object) -> None:
        """Nothing: what is said may be private."""

    def _send(self, status: int, data: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _said(self, status: int, why: str) -> None:
        self._send(status, json.dumps({"error": why}).encode())

    def _ours(self) -> bool:
        """A page in a browser on this computer could ask too; it always names itself."""
        if _LOCAL.fullmatch(self.headers.get("Host", "")) and not self.headers.get("Origin"):
            return True
        self._said(403, "only for programs on this computer")
        return False

    def do_GET(self) -> None:
        if not self._ours():
            return
        if self.path != "/props":
            return self._said(404, "no such path")
        self._send(200, json.dumps({"is_sleeping": self.server.speaker.asleep}).encode())

    def do_POST(self) -> None:
        if not self._ours():
            return
        size = self.headers.get("Content-Length", "")
        if self.path != "/tts":
            return self._said(404, "no such path")
        if not (size.isascii() and size.isdigit()) or int(size) > MAX_BODY:
            return self._said(413, "too much")
        try:
            sound = self.server.speaker.say(*asked(self.rfile.read(int(size))))
        except Bad as exc:
            print(f"voice: {exc}", file=sys.stderr, flush=True)
            return self._said(400, str(exc))
        except Exception as exc:  # the next sentence may work
            print(f"voice: {type(exc).__name__}", file=sys.stderr, flush=True)
            return self._said(500, "failed")
        with contextlib.suppress(OSError):  # the panel does not wait for ever
            self._send(200, sound, "audio/wav")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this would let a second program answer on the same port.
    allow_reuse_address = sys.platform != "win32"


def serve(speaker: Speaker, port: int) -> ThreadingHTTPServer:
    server = Server(("127.0.0.1", port), Handler)
    server.speaker = speaker
    return server


def _rests(speaker: Speaker) -> None:
    while True:
        time.sleep(5)
        try:
            speaker.rest()
        except Exception as exc:  # try again later
            print(f"voice: {type(exc).__name__}", file=sys.stderr, flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--model", default="openbmb/VoxCPM2", help="a folder, or a name to download")
    p.add_argument("--port", type=int, default=8768)
    p.add_argument("--steps", type=int, default=10, help="fewer is faster and rougher")
    p.add_argument("--sleep-idle-seconds", type=float, default=300)
    p.add_argument("--unload-idle-seconds", type=float, default=1800)
    p.add_argument("--load-ram-mb", type=float, default=10_000, help="free, or it is not loaded")
    p.add_argument("--keep-ram-mb", type=float, default=4_000, help="free, or it does not stay")
    a = p.parse_args()
    speaker = Speaker(
        VoxCPM(a.model, a.steps, a.load_ram_mb),
        a.sleep_idle_seconds,
        unload_s=a.unload_idle_seconds,
        short=lambda: free_ram_mb() < a.keep_ram_mb,
    )
    server = serve(speaker, a.port)
    threading.Thread(target=_rests, args=(speaker,), daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
