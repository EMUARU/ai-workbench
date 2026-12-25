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

const UNREAD = {
  none: "這支手機沒有自己的中文聲音，不能唸。",
  tap: "有新的回覆，按「開始唸」就唸。",
  stuck: "剛才沒唸出來，文字在聊天裡。",
};

/** Reads answers with the phone's own voice, one piece at a time. ``changed`` is called when
 *  it starts and ends, ``failed`` with what to tell the owner. */
export function makeReader({ changed, failed }) {
  const mouth = window.speechSynthesis;
  mouth?.getVoices(); // asks for the list: some phones hand it over only a moment later
  let todo = []; // pieces, the first one is being read
  let now = null; // the utterance: some phones forget one that nobody holds, and never end it
  let allowed = false; // phones let a page speak only once it was tapped
  let timer = 0;
  let looked = 0;

  function hush() {
    clearTimeout(timer);
    if (now) {
      now = null; // first: what it reports from here on does not count
      mouth.cancel();
    }
  }

  function quiet() {
    const was = todo.length;
    todo = [];
    hush();
    if (was) changed();
  }

  function fail(why) {
    if (why === "stuck") allowed = false;
    quiet();
    failed(UNREAD[why]);
  }

  function say(text, voice, ended) {
    hush();
    const u = (now = new SpeechSynthesisUtterance(text));
    u.voice = voice;
    u.lang = voice.lang;
    u.onend = () => u === now && ended();
    u.onerror = (e) => u === now && (["canceled", "interrupted"].includes(e.error) ? ended() : fail("stuck"));
    mouth.speak(u);
    return u;
  }

  function next() {
    clearTimeout(timer);
    if (!todo.length || !allowed) return;
    const voices = mouth.getVoices();
    if (!voices.length && looked++ < 12) return void (timer = setTimeout(next, 250));
    const voice = voiceOf(voices);
    if (!voice) return fail("none");
    const text = todo[0];
    say(text, voice, () => {
      clearTimeout(timer);
      now = null;
      todo.shift();
      if (todo.length) next();
      else changed();
    });
    // Not every phone tells when it could not speak, or when it is done.
    timer = setTimeout(() => fail("stuck"), 10_000 + 700 * text.length);
  }

  return {
    quiet,
    reading: () => todo.length > 0,
    /** Something is to be read, but the phone wants a tap first. */
    waits: () => todo.length > 0 && !allowed,
    read(text) {
      const first = !todo.length;
      todo.push(...aloud(text));
      if (!first || !todo.length) return;
      looked = 0;
      if (!mouth) return fail("none");
      if (allowed) next();
      else failed(UNREAD.tap);
      changed();
    },
    /** Within a tap. An iPhone wants something spoken in it, so without words it is silence. */
    wake() {
      if (!mouth || allowed) return;
      const voice = voiceOf(mouth.getVoices());
      if (!voice && !todo.length) return;
      allowed = true;
      if (todo.length) {
        next();
        setTimeout(changed); // later: the tapped button still has to know what it was
      } else say(" ", voice, () => (now = null)).volume = 0;
    },
  };
}
