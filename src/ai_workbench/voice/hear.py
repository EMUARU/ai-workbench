"""Turn one recording into words on this computer: python -I hear.py HOME FILE.wav

Prints only the text, as UTF-8; nothing when nobody spoke. ``ear.py`` does the work and
stays ready for a while; when it cannot be reached, this program does it alone (slower).
Works offline: the model is HOME/model.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
START_S = 20.0  # until a new ear answers its door
RATE = 16000  # what the model hears
WAYS = (("cuda", "int8_float16"), ("cpu", "int8"))


def sound(path: str):
    import numpy as np

    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV")
        rate, channels = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    if rate == RATE or not len(x):
        return x
    # Band-limited resampling: keep the spectrum, change its length.
    size = round(len(x) * RATE / rate)
    spectrum = np.fft.rfft(x)
    keep = np.zeros(size // 2 + 1, spectrum.dtype)
    n = min(len(keep), len(spectrum))
    keep[:n] = spectrum[:n]
    return (np.fft.irfft(keep, size) * (size / len(x))).astype(np.float32)


def _find_cuda() -> None:
    """NVIDIA's own installer puts its programs where Python does not look."""
    if not WINDOWS:
        return
    base = Path(
        os.environ.get("PROGRAMFILES", r"C:\Program Files"), "NVIDIA GPU Computing Toolkit", "CUDA"
    )
    for folder in sorted(base.glob("v12*/bin"), reverse=True):
        os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
        os.add_dll_directory(str(folder))


def load(home: Path, *ways: tuple[str, str]):
    """The model and where it runs: the graphics card when that works, else the processor."""
    os.environ["HF_HUB_OFFLINE"] = "1"  # never look for a model on the net
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    _find_cuda()
    import numpy as np
    from faster_whisper import WhisperModel

    last = None
    for device, kind in ways or WAYS:
        try:
            model = WhisperModel(
                str(home / "model"),
                device=device,
                compute_type=kind,
                cpu_threads=min(8, os.cpu_count() or 4),
                local_files_only=True,
            )
            if device == "cuda":  # a missing CUDA program is only noticed when it is used
                list(model.transcribe(np.zeros(RATE, np.float32), language="zh")[0])
            return model, device
        except (RuntimeError, ValueError, OSError) as exc:
            last = exc
    raise RuntimeError(f"no model: {last}")


def words(model, audio) -> str:
    if not len(audio):
        return ""
    parts, _ = model.transcribe(
        audio,
        language="zh",
        beam_size=5,
        vad_filter=True,  # silence must not become invented words
        condition_on_previous_text=False,
        without_timestamps=False,  # without them, words at a 30 s border get lost
    )
    return "".join(p.text for p in parts).strip()


def ask(home: Path, path: str) -> dict:
    import ear

    end, started = time.monotonic() + START_S, False
    while time.monotonic() < end:
        said = ear.call(home, {"path": path})
        if said is not None:
            return said
        if not started:
            started = True
            launch(home)
        time.sleep(0.1)
    return {"error": "no answer"}


def launch(home: Path) -> None:
    """Outlives the program that asked, also when that one cleans up after itself."""
    quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    cmd = [sys.executable, "-I", str(HERE / "ear.py"), str(home)]
    if not WINDOWS:
        subprocess.Popen(cmd, start_new_session=True, cwd=home, **quiet)  # noqa: S603
        return
    cmd[0] = str(Path(sys.executable).with_name("pythonw.exe"))
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        away = flags | subprocess.CREATE_BREAKAWAY_FROM_JOB
        subprocess.Popen(cmd, creationflags=away, cwd=home, **quiet)  # noqa: S603
    except OSError:
        subprocess.Popen(cmd, creationflags=flags, cwd=home, **quiet)  # noqa: S603


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if len(sys.argv) != 3:
        print("usage: hear.py HOME FILE.wav", file=sys.stderr)
        return 2
    home, path = Path(sys.argv[1]).resolve(), str(Path(sys.argv[2]).resolve())
    said = ask(home, path)
    if "text" not in said:
        print(f"hear: alone, because: {said.get('error')}", file=sys.stderr)
        said = {"text": words(load(home)[0], sound(path))}
    if said["text"]:
        print(said["text"])
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # skip the slow release of the graphics card's memory
