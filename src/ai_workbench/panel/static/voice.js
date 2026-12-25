// Hearing answers is at the end. Saying instead of typing: the phone records, the laptop turns it into words (chat.hear).
// The recording lives in this page's memory only, and only until its words are there.

import { HEAR_MAX_S, HEAR_RATE, aloud, ulaw, voiceOf } from "./model.js";

const QUIET = 0.01; // the loudest moment of a recording in which nobody spoke

/** ``hear(sound)`` gives { why, text }. ``done(text, tapped)`` gets the words, and whether
 *  the owner ended the recording, not a call, the limit or a hidden page; ``failed(why)`` the
 *  reason when there are none, ``changed`` is called when something to show is different. */
export function makeVoice({ hear, done, failed, changed }) {
  let state = ""; // "" | "opening" | "on" | "hearing" | "kept": not heard yet, can be tried again
  let turn = 0; // goes up with every start and end: an older step must not go on
  let recorder = null;
  let context = null;
  let stream = null;
  let begun = 0;
  let level = 0;
  let ticker = 0;
  let sound = null;
  let tapped = false;

  function to(next) {
    state = next;
    changed();
  }

  /** The microphone is really off: its light on the phone goes out. */
  function mute() {
    clearInterval(ticker);
    for (const t of stream?.getTracks() ?? []) t.stop();
    recorder = stream = null;
    level = 0;
  }

  function release() {
    mute();
    context?.close().catch(() => {});
    context = null;
  }

  async function start() {
    if (state) return;
    const mine = ++turn;
    tapped = false;
    to("opening");
    try {
      context = new AudioContext(); // in the tap itself, or iPhones keep it silent
      const got = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      if (mine !== turn) return got.getTracks().forEach((t) => t.stop());
      stream = got;
      const parts = [];
      const rec = (recorder = new MediaRecorder(stream));
      rec.addEventListener("dataavailable", (e) => e.data.size && parts.push(e.data));
      rec.addEventListener("stop", () => mine === turn && ended(new Blob(parts, { type: rec.mimeType })));
      stream.getAudioTracks()[0].addEventListener("ended", () => finish()); // a call came in
      const meter = context.createAnalyser();
      context.createMediaStreamSource(stream).connect(meter);
      const wave = new Float32Array(meter.fftSize);
      rec.start(1000);
      begun = Date.now();
      ticker = setInterval(() => {
        meter.getFloatTimeDomainData(wave);
        level = Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length);
        if (Date.now() - begun >= HEAR_MAX_S * 1000) finish();
        else changed();
      }, 100);
      to("on");
    } catch (e) {
      if (mine !== turn) return;
      cancel();
      failed(e?.name === "NotAllowedError" ? "nomic" : "mic");
    }
  }

  function finish(byTap = false) {
    if (state !== "on" || recorder?.state !== "recording") return;
    tapped = byTap;
    recorder.stop();
  }

  /** The page is put away: it records nothing from here on. */
  function leave() {
    if (state === "opening") cancel();
    else finish();
  }

  async function ended(blob) {
    const mine = turn;
    mute(); // before anything that may take time or be put to sleep
    to("hearing");
    try {
      const whole = await context.decodeAudioData(await blob.arrayBuffer());
      const small = new OfflineAudioContext(1, Math.min(HEAR_MAX_S, whole.duration) * HEAR_RATE + 1, HEAR_RATE);
      const from = small.createBufferSource();
      from.buffer = whole;
      from.connect(small.destination);
      from.start();
      const samples = (await small.startRendering()).getChannelData(0).subarray(0, HEAR_MAX_S * HEAR_RATE);
      if (mine !== turn) return;
      release();
      if (!samples.some((x) => Math.abs(x) > QUIET)) {
        to("");
        return failed("quiet");
      }
      sound = ulaw(samples);
    } catch {
      if (mine !== turn) return;
      cancel();
      return failed("mic");
    }
    ask();
  }

  async function ask() {
    if (!sound) return;
    const mine = turn;
    to("hearing");
    const { why, text } = await hear(sound);
    if (mine !== turn) return;
    const words = String(text ?? "").trim();
    if (!why && words) {
      sound = null;
      to("");
      done(words, tapped);
    } else {
      to("kept"); // what was said is not lost: the same recording can be tried again
      failed(why || "unheard");
    }
  }

  function cancel() {
    turn++;
    release();
    sound = null;
    to("");
  }

  return {
    start, leave, cancel, again: ask,
    finish: () => finish(true),
    state: () => state,
    level: () => level,
    seconds: () => Math.floor((Date.now() - begun) / 1000),
  };
}

/** Reads answers with the phone's own voice. ``changed`` is called when it starts and ends. */
export function makeReader({ changed }) {
  const mouth = window.speechSynthesis;
  mouth?.getVoices(); // asks for the list: some phones hand it over only a moment later
  let waiting = 0; // pieces not finished yet
  let turn = 0;

  function quiet() {
    if (!waiting) return;
    turn++;
    waiting = 0;
    mouth.cancel();
    changed();
  }

  /** False: this phone has no Chinese voice of its own. */
  function read(text) {
    const voice = mouth && voiceOf(mouth.getVoices());
    if (!voice) return false;
    const mine = turn;
    for (const piece of aloud(text)) {
      const u = new SpeechSynthesisUtterance(piece);
      u.voice = voice;
      u.lang = voice.lang;
      u.onend = u.onerror = () => {
        if (mine !== turn) return;
        waiting--;
        if (!waiting) changed();
      };
      waiting++;
      mouth.speak(u);
    }
    changed();
    return true;
  }

  return {
    read, quiet,
    reading: () => waiting > 0,
    /** Within a tap: iPhones let a page speak later only if it spoke in one. */
    wake() {
      if (!mouth || waiting) return;
      const u = new SpeechSynthesisUtterance(" ");
      u.volume = 0;
      mouth.speak(u);
    },
  };
}
