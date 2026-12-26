// Hearing answers is at the end. Saying instead of typing: the phone records, the laptop turns it into words (chat.hear).
// The recording lives in this page's memory only, and only until its words are there.

import { HEAR_MAX_S, HEAR_RATE, ulaw, voiceOf } from "./model.js";

const BEFORE_MS = 1100; // of a recording that began before the owner did: their first word
const QUIET = 0.01; // the loudest moment of a recording in which nobody spoke

/** ``hear(sound)`` gives { why, text }. ``done(text, tapped)`` gets the words, and whether
 *  the owner ended the recording (true) or was heard to stop ("auto"), not a call, the limit or a hidden page; ``failed(why)`` the
 *  reason when there are none, ``changed`` is called when something to show is different.
 *  ``barged`` is called when someone speaks while an answer is read (``watch``), with false when the
 *  microphone cannot do that.
 *  ``warm`` lets the laptop get ready while the owner speaks. While ``stays()``, the sound
 *  system of the phone stays open: an iPhone opens it only in a tap. */
export function makeVoice({ hear, warm, done, failed, changed, stays, barged }) {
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
  let watcher = null; // set while it only waits for somebody to speak: state stays ""
  let from = 0; // when what is to be heard begins, if not with the recording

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
    watcher = null;
    mute();
    if (stays()) return;
    context?.close().catch(() => {});
    context = null;
  }

  /** ``listener``: ends the recording by itself (makeListener). */
  async function start(listener = null) {
    if (state) return;
    if (watcher) cancel();
    to("opening");
    open(listener);
  }

  /** While an answer is read: the microphone is open, and with ``heard`` telling that someone
   *  speaks it becomes a recording that has their first word too. Without a microphone nothing
   *  is said about it: the button still works. */
  function watch(heard, listener) {
    if (state || watcher) return;
    watcher = heard;
    open(listener);
  }

  async function open(listener) {
    const mine = ++turn;
    tapped = false;
    from = 0;
    try {
      context ??= new AudioContext(); // in the tap itself, or iPhones keep it silent
      const got = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      if (mine !== turn) return got.getTracks().forEach((t) => t.stop());
      stream = got;
      if (!watcher) warm();
      const parts = [];
      const rec = (recorder = new MediaRecorder(stream));
      rec.addEventListener("dataavailable", (e) => e.data.size && parts.push(e.data));
      rec.addEventListener("stop", () => mine === turn && (watcher ? cancel() : ended(new Blob(parts, { type: rec.mimeType }))));
      stream.getAudioTracks()[0].addEventListener("ended", () => finish()); // a call came in
      const meter = context.createAnalyser();
      context.createMediaStreamSource(stream).connect(meter);
      const wave = new Float32Array(meter.fftSize);
      rec.start(1000);
      begun = Date.now();
      ticker = setInterval(() => {
        meter.getFloatTimeDomainData(wave);
        level = Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length);
        if (watcher) {
          if (!watcher(level)) return;
          watcher = null;
          begun = Date.now();
          from = begun - BEFORE_MS;
          warm();
          to("on");
          return barged(true);
        }
        const heard = listener?.(level, Date.now()); // only in a conversation
        if (heard === "nobody") {
          cancel();
          return failed("nobody");
        }
        if (heard) finish("auto");
        else if (Date.now() - begun >= HEAR_MAX_S * 1000) finish();
        else changed();
      }, 100);
      if (!watcher) to("on");
    } catch (e) {
      if (mine !== turn) return;
      const only = watcher;
      cancel();
      if (only) return barged(false);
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
    if (state === "opening" || watcher) cancel();
    else finish();
  }

  async function ended(blob) {
    const mine = turn;
    const lasts = from ? (Date.now() - from) / 1000 : Infinity;
    mute(); // before anything that may take time or be put to sleep
    to("hearing");
    try {
      const whole = await context.decodeAudioData(await blob.arrayBuffer());
      const skip = Math.max(0, whole.duration - lasts);
      const small = new OfflineAudioContext(1, Math.min(HEAR_MAX_S, whole.duration - skip) * HEAR_RATE + 1, HEAR_RATE);
      const source = small.createBufferSource();
      source.buffer = whole;
      source.connect(small.destination);
      source.start(0, skip);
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
    start, watch, release: () => (watcher ? cancel() : !state && release()), leave, cancel, again: ask,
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

/** Reads answers one piece at a time: with ``fetched(text)`` (a sound from the laptop, or null)
 *  while the laptop has a voice, else with the phone's own. ``changed`` is called when it starts
 *  and ends, ``failed`` with what to tell the owner. */
export function makeReader({ changed, failed, fetched }) {
  const mouth = window.speechSynthesis;
  mouth?.getVoices(); // asks for the list: some phones hand it over only a moment later
  let todo = []; // { text, sound }: the first one is being read
  let last = ""; // what was read before it
  let holds = false; // stopped for a moment
  let now = null; // what is being read: an utterance (some phones forget one that nobody holds) or a sound
  let allowed = false; // phones let a page speak only once it was tapped
  let timer = 0;
  let looked = 0;
  let laptop = false; // it has a voice
  let rests = 0; // until when it is not asked, because it failed: one voice for the whole answer
  let context = null;

  const own = () => laptop && context && Date.now() >= rests; // its sound system opens in a tap

  function hush() {
    clearTimeout(timer);
    if (!now) return;
    const was = now;
    now = null; // first: what it reports from here on does not count
    if (was.stop) was.stop();
    else if (was.text !== undefined) mouth.cancel();
  }

  function quiet() {
    const was = todo.length;
    todo = [];
    last = "";
    holds = false;
    hush();
    if (was) changed();
  }

  function fail(why) {
    if (why === "stuck") allowed = false;
    quiet();
    failed(UNREAD[why]);
  }

  function over() {
    clearTimeout(timer);
    now = null;
    last = todo.shift().text;
    if (todo.length) next();
    else changed();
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

  /** The next two are made ahead, so that there is no gap between sentences. */
  const ahead = () => own() && allowed && todo.slice(0, 2).forEach((p) => (p.sound ??= fetched(p.text).then((data) => data && context.decodeAudioData(data)).catch(() => null)));

  async function play(piece) {
    ahead();
    const mine = (now = {});
    const sound = await piece.sound;
    if (mine !== now) return;
    if (!sound) {
      rests = Date.now() + 60_000;
      now = null;
      return next(); // the same piece with the phone's voice
    }
    const from = context.createBufferSource();
    mine.stop = () => from.stop();
    from.buffer = sound;
    from.connect(context.destination);
    from.onended = () => mine === now && over();
    from.start();
    mine.sounds = true;
    timer = setTimeout(() => fail("stuck"), 1000 * sound.duration + 5000);
  }

  function next() {
    clearTimeout(timer);
    if (!todo.length || !allowed || holds) return;
    if (own()) return void play(todo[0]);
    if (!mouth) return fail("none");
    const voices = mouth.getVoices();
    if (!voices.length && looked++ < 12) return void (timer = setTimeout(next, 250));
    const voice = voiceOf(voices);
    if (!voice) return fail("none");
    const { text } = todo[0];
    say(text, voice, over);
    // Not every phone tells when it could not speak, or when it is done.
    timer = setTimeout(() => fail("stuck"), 10_000 + 700 * text.length);
  }

  return {
    quiet,
    /** Stops in the middle of a sentence; ``go`` begins that sentence again. */
    hold() {
      holds = true;
      hush();
    },
    go() {
      if (!holds) return;
      holds = false;
      next();
    },
    /** The sentences that the microphone may have heard. */
    lately: () => last + (todo[0]?.text ?? ""),
    reading: () => todo.length > 0,
    /** Something can be heard right now: not while its sound is still being made. */
    sounds: () => Boolean(now?.sounds || now?.text),
    /** Something is to be read, but the phone wants a tap first. */
    waits: () => todo.length > 0 && !allowed,
    able: () => laptop || Boolean(mouth && voiceOf(mouth.getVoices())),
    /** Whether the laptop has a voice. */
    voiced(yes) {
      laptop = yes;
      if (yes && !context && !mouth) allowed = false; // the next tap opens it
    },
    read(pieces) {
      const first = !todo.length;
      todo.push(...pieces.map((text) => ({ text, sound: null })));
      if (!first) return void ahead();
      if (!todo.length) return;
      looked = 0;
      if (!mouth && !laptop) return fail("none");
      if (allowed) next();
      else failed(UNREAD.tap);
      changed();
    },
    /** Within a tap. An iPhone wants something spoken in it, so without words it is silence. */
    wake() {
      if (laptop) {
        context ??= new AudioContext();
        if (context.state === "suspended") context.resume().catch(() => {});
      }
      if (allowed || !(mouth || laptop)) return;
      const voice = mouth && voiceOf(mouth.getVoices());
      if (!voice && !laptop && !todo.length) return;
      allowed = true;
      if (todo.length) {
        next();
        setTimeout(changed); // later: the tapped button still has to know what it was
      } else if (voice) say(" ", voice, () => (now = null)).volume = 0;
    },
  };
}
