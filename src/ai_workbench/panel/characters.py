"""Voices that the owner makes: a program on this computer reads a sentence as a character
copied from a short recording (docs/panel.md, #63).

``[panel] panel_characters`` is a folder with ``characters.toml`` and the recordings. The
program is ``scripts/voice_server.py`` or llama.cpp's ``llama-server`` with a speech model, on
this machine only. It holds half of a small graphics card, so it must be started with
``--sleep-idle-seconds``, and it is not woken while something else, such as a game, has the
card.
"""

from __future__ import annotations

import base64
import http.client
import json
import re
import shutil
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from ..secretary.config import SecretaryConfig

FILE = "characters.toml"
PREFIX = "own-"  # so that a character is never taken for a voice of another service
WAIT_S = 7.0  # for one sentence, once it is its turn
ALL_S = 9.0  # the turn included; then there is still time to ask another voice
WAKE_S = 60.0  # the model is read from the disk
REST_S = 60.0  # after a failure: one voice for the rest of the answer
MAX_REF = 6_000_000  # bytes of one recording; 30 s at 48 kHz are 3 MB
MAX_CREDIT = 200
MAX_SAID = 600  # characters of what one recording says
MAX_SOUND = 18_000_000
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
_KANA = re.compile(r"[\u3041-\u30ff]")
_BRACKETS = re.compile(r"[()（）]")
_STYLE = ("sound", "how", "said", "timbre")

_rests_until = 0.0
_waking = threading.Lock()
_turn = threading.Lock()  # the page asks for two sentences at once, the program makes one


class Unready(Exception):
    """The character cannot speak now. Its text is for the log and says nothing private."""


@dataclass(frozen=True)
class Style:
    """How a character speaks one language."""

    sound: Path
    how: str = ""  # a description, or
    said: str = ""  # the words of the recording: the sentence then continues it
    timbre: Path | None = None  # another recording for the voice alone


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    zh: Style
    ja: Style  # for sentences with kana
    seed: int = 1  # the same one each time, or every sentence sounds like someone else


def load(cfg: SecretaryConfig) -> list[Character]:
    """The characters in the owner's folder. ValueError, in words, when it is not right."""
    if not cfg.panel_characters:
        return []
    folder, data = Path(cfg.panel_characters), _file(cfg)
    found: list[Character] = []
    rows = data.get("character")
    for row in rows if isinstance(rows, list) else []:
        found.append(_character(folder, row))
    if not found:
        raise ValueError(f"panel_characters：{FILE} 裡沒有 [[character]]")
    if len({c.id for c in found}) < len(found):
        raise ValueError(f"panel_characters：{FILE} 有兩個一樣的 id")
    credit = data.get("credit", "")
    if not isinstance(credit, str) or len(credit) > MAX_CREDIT:
        raise ValueError(f"panel_characters：credit 要是 {MAX_CREDIT} 個字以內的文字")
    return found


def _file(cfg: SecretaryConfig) -> dict:
    folder = Path(cfg.panel_characters)
    try:
        return tomllib.loads((folder / FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"panel_characters：讀不到 {FILE}（{type(exc).__name__}）") from None
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"panel_characters：{FILE} 寫錯了：{exc}") from None


def _character(folder: Path, row: object) -> Character:
    row = row if isinstance(row, dict) else {}
    given = {k: row.get(k, "") for k in ("id", "name", *_STYLE, *(f"{k}_ja" for k in _STYLE))}
    if not all(isinstance(v, str) for v in given.values()) or not _ID.fullmatch(given["id"]):
        raise ValueError("panel_characters：id 要用小寫英文、數字和 -，其他要是文字")
    if not given["name"].strip() or len(given["name"]) > 20:
        raise ValueError(f"panel_characters：{given['id']} 的 name 要 1 到 20 個字")
    seed = row.get("seed", 1)
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError(f"panel_characters：{given['id']} 的 seed 要是 0 以上的整數")
    zh = _style(folder, given, "")
    if given["sound_ja"]:
        ja = _style(folder, given, "_ja")
    elif given["said_ja"] or given["timbre_ja"]:
        raise ValueError(
            f"panel_characters：{given['id']} 的 said_ja、timbre_ja 要和 sound_ja 一起"
        )
    else:
        ja = replace(zh, how=_plain(given["how_ja"]) or zh.how)
    return Character(given["id"], given["name"].strip(), zh, ja, seed)


def _style(folder: Path, given: dict[str, str], lang: str) -> Style:
    who, said = given["id"], given["said" + lang].strip()
    if len(said) > MAX_SAID:
        raise ValueError(f"panel_characters：{who} 的 said{lang} 超過 {MAX_SAID} 個字")
    sound = _recording(folder, who, "sound" + lang, given["sound" + lang])
    timbre = given["timbre" + lang]
    other = _recording(folder, who, "timbre" + lang, timbre) if timbre else None
    if other and not said:
        raise ValueError(f"panel_characters：{who} 的 timbre{lang} 要和 said{lang} 一起")
    return Style(sound, _plain(given["how" + lang]), said, other)


def _recording(folder: Path, who: str, key: str, name: str) -> Path:
    sound = folder / name
    if Path(name).name != name or sound.suffix not in (".wav", ".mp3"):
        raise ValueError(f"panel_characters：{who} 的 {key} 要是同一個資料夾的 wav 或 mp3")
    if not sound.is_file() or sound.stat().st_size > MAX_REF:
        raise ValueError(f"panel_characters：{who} 的 {key} 不在，或超過 6 MB")
    return sound


def _plain(how: str) -> str:
    # A bracket would end the description early, and the rest would be read aloud.
    return _BRACKETS.sub(" ", how).strip()


def names(cfg: SecretaryConfig) -> dict[str, str]:
    """What the page offers: ``own-girl`` → 美少女. A folder that broke later offers nothing."""
    try:
        return {PREFIX + c.id: c.name for c in load(cfg)}
    except ValueError:
        return {}


def credit(cfg: SecretaryConfig) -> str:
    """Whose recordings these are, as the owner wrote it; many speakers ask to be named."""
    if not cfg.panel_characters:
        return ""
    try:
        load(cfg)
        return str(_file(cfg).get("credit", "")).strip()
    except ValueError:
        return ""


def say(cfg: SecretaryConfig, voice: str, text: str) -> bytes:
    """``text`` as the bytes of a wav file, or ``Unready``."""
    global _rests_until
    if time.monotonic() < _rests_until:
        raise Unready("it failed a moment ago")
    who = _named(cfg, voice)
    ends = time.monotonic() + ALL_S
    try:
        if not _turn.acquire(timeout=ALL_S):
            raise Unready("too slow")
        try:
            if _asleep(cfg):
                wake(cfg, voice)
                raise Unready("asleep")
            if (left := min(WAIT_S, ends - time.monotonic())) <= 0:
                raise Unready("too slow")
            return _made(cfg, who, text, left)
        finally:
            _turn.release()
    except Unready:
        _rests_until = time.monotonic() + REST_S
        raise


def wake(cfg: SecretaryConfig, voice: str) -> None:
    """The model gets ready while the answer is still being written. Returns at once."""
    who = _named(cfg, voice)

    def work() -> None:
        global _rests_until
        try:
            if _asleep(cfg) and _room(cfg):
                _made(cfg, who, "好。", WAKE_S)
                _rests_until = 0.0
        except Unready:
            pass
        finally:
            _waking.release()

    if _waking.acquire(blocking=False):
        threading.Thread(target=work, daemon=True).start()


def _named(cfg: SecretaryConfig, voice: str) -> Character:
    try:
        return next(c for c in load(cfg) if PREFIX + c.id == voice)
    except (ValueError, StopIteration):
        raise Unready("no such character") from None


def _asleep(cfg: SecretaryConfig) -> bool:
    try:
        return json.loads(_ask(cfg, "GET", "/props", None, 2.0)).get("is_sleeping") is True
    except (ValueError, AttributeError):
        raise Unready("not the program that was expected") from None


def _room(cfg: SecretaryConfig) -> bool:
    """Whether the graphics card has room. Without NVIDIA's tool nobody knows: then yes."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return True
    ask = [tool, "--query-gpu=memory.free", "--format=csv,noheader,nounits"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(  # noqa: S603 - fixed words, no shell
            ask, capture_output=True, text=True, timeout=5, check=True, creationflags=flags
        ).stdout
        return max(int(line) for line in out.split()) >= cfg.panel_characters_free_mb
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _made(cfg: SecretaryConfig, who: Character, text: str, wait_s: float) -> bytes:
    style = who.ja if _KANA.search(text) else who.zh
    try:
        refs = {"speaker_ref_b64": base64.b64encode(style.sound.read_bytes()).decode()}
        if style.timbre:
            refs["timbre_ref_b64"] = base64.b64encode(style.timbre.read_bytes()).decode()
    except OSError:
        raise Unready("its recording is gone") from None
    # Brackets at the start would be taken for a description of the voice and not be read.
    words = _BRACKETS.sub("，", text).strip("， ")
    if not words:
        raise Unready("nothing to say")
    if style.said:  # the recording shows how; a description would change the voice
        refs["speaker_ref_text"] = style.said
    elif style.how:
        words = f"({style.how}){words}"
    body = {"input": words, **refs, "seed": who.seed}
    sound = _ask(cfg, "POST", "/tts", json.dumps(body).encode(), wait_s)
    if sound[:4] != b"RIFF" or len(sound) > MAX_SOUND:
        raise Unready("no sound came back")
    return sound


def _ask(cfg: SecretaryConfig, method: str, path: str, body: bytes | None, wait_s: float) -> bytes:
    ends = time.monotonic() + wait_s
    conn = http.client.HTTPConnection("127.0.0.1", cfg.panel_characters_port, timeout=wait_s)
    try:
        conn.request(method, path, body, {"Content-Type": "application/json"} if body else {})
        res = conn.getresponse()
        data = b""
        while (more := res.read1(65_536)) and len(data) <= MAX_SOUND:
            data += more
            if time.monotonic() > ends:
                raise Unready("too slow")
    except (OSError, http.client.HTTPException) as exc:
        raise Unready(type(exc).__name__) from None
    finally:
        conn.close()
    if res.status != 200:
        raise Unready(f"status {res.status}")
    return data
