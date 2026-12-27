// The conversation inside the panel: listening, the outbox, and what is on the screen.
// Rules without a page are in model.js; what holds and why is in docs/panel.md.
import { base64, makePhotos, ready } from "./photos.js";
import { makeRich } from "./draw.js";
import { makeReader, makeVoice } from "./voice.js";
import { CARD, ownVoice, aloud, aloudSoFar, dreamt, makeListener, makeWatcher, meant, lastDay, sections, aimOf, merged, saidSince, UNHEARD, HEAR_MAX_S, MAX_ALL, MAX_PHOTOS, MAX_SEND, UNDO_MS, UNSEEN_MS, WHY, afterTry, again, ago, askOld, cleanOutbox, clock, delivered, gist, missing, nextToSend, openAnswers, paused, sayLine } from "./model.js";

const KEYS = { outbox: "panel-outbox", draft: "panel-draft", shots: "panel-shots", talk: "panel-talk", answers: "panel-answers", aim: "panel-aim", seen: "panel-seen", space: "panel-space" };
const KEEP = 40; // messages in the copy for offline
const KEEP_CARD = 12; // of each card
const HEAVY = 4; // tries with photos that do not get through before the page asks
const QUIET_MS = 40_000; // the laptop is heard every 15 s; longer means the line is dead
const SHOWN = 60;
const SHOWN_MAX = 500; // as in chat.py

/**
 * ``h``, ``stored``, ``store``: see app.js. ``changed`` is called when something the home
 * view shows may be different, ``look`` opens a photo, ``open`` a card, ``choose`` asks what
 * the next words are about. ``sample`` is a made-up conversation for the preview.
 */
export function makeChat({ h, stored, store, changed, look, open, choose, pins, sample, went }) {
  const $ = (id) => document.getElementById(id);
  const box = $("say");
  const photos = makePhotos();
  let shots = []; // photos chosen for the message being written
  let shotsId = ""; // the id they are kept under, and that their message will have
  let adding = 0; // being made smaller
  let era = 0; // goes up when all is forgotten: work begun before must not write any more
  let on = false; // the laptop offers chat
  let inView = false;
  let undoable = true;
  let mouth = false; // the laptop turns speech into words
  let handsfree = false;
  let pause = "normal";
  let voiceName = ""; // the laptop's voice that the owner chose
  let barge = true; // speaking stops what is being read
  let talking = null; // a conversation by voice: { card, id, said, since, missed, cut, wrong }, cut: somebody spoke while it read, wrong: how often that was nothing, id: the message that waits for its answer
  let doubt = null; // what was read when a conversation ended while somebody may have cut in
  let warmed = 0;
  let reads = null; // which answers are read aloud; null: just opened
  let dictated = false; // the box holds words that were spoken
  let byVoice = false; // the last message was
  const heardOf = new Map(); // card -> ids of its messages that were read or are old; none: not known yet
  const hushed = new Set(); // cards whose answer was stopped: what is left of it is not read
  const skipped = new Set(); // of these, those of which some has come
  let held = false; // something may wait to be read until the microphone is off
  let talkAt = 0; // from when on the button opens the microphone
  let chief = "總管";
  let source = null;
  let live = false; // the picture is from the open connection
  let wasLive = false;
  let heard = 0;
  let fails = 0;
  let timer = 0; // for the next connection
  let shown = SHOWN;
  let talk = null; // the everyday conversation
  const cards = new Map(); // card -> its own conversation, as ``talk``
  let carded = false; // the laptop offers cards
  let things = []; // the owner's list, as far as the laptop sends it
  const known = new Map(); // card -> { text, space }: also those not on that list any more
  let longer = true; // the list has more than the laptop sends, or was not read yet
  let spaces = []; // the open projects
  let read_ = false; // they were read at least once
  let space = ""; // the one on the screen: a project's id, or "" for everyday
  let aimed = null; // what the owner chose the next words to be about; null: guess
  let outbox = [];
  let answers = {};
  const lost = new Set();
  let sending = "";
  let leaving = null; // the page is hidden: the ids it still hands over, and no others
  let sentAt = 0;
  let tries = 0;
  const slow = new Map(); // card -> { n, at }: its conversation takes nothing before ``at``
  let heavy = { id: "", n: 0 }; // tries in a row in which this message's photos did not get through
  let pumpTimer = 0;
  const stopping = new Map(); // card -> the answer that is being stopped
  let tick = 0;
  let told = "";
  const rows = new Map(); // id -> { was, el }: a row that did not change stays the same element

  // --- cards and spaces -----------------------------------------------------------------

  const NONE = { session: "", messages: [], waiting: [], more: false, busy: false, run: "", saying: "" };
  /** The conversation about ``card``; one that was never opened is empty. */
  const of = (card) => (card ? cards.get(card) ?? NONE : talk);
  const every = () => [talk, ...cards.values()].filter(Boolean);
  /** Which space a card is shown in. One of a closed project is not lost: it is in everyday. */
  const homeOf = (card) => {
    const id = !card || card.startsWith("S") ? card : known.get(card)?.space ?? cards.get(card)?.space ?? "";
    return !read_ || spaces.some((s) => s.id === id) ? id : "";
  };
  /** The name of a card or a space. A number says more than a wrong name. */
  const titleOf = (card) => (card ? spaces.find((s) => s.id === card)?.name ?? known.get(card)?.text ?? cards.get(card)?.title ?? card : "日常");
  const inSpace = (id) => every().filter((t) => homeOf(t.card ?? "") === id);
  const lately = (card) => Math.max(0, ...of(card)?.messages.filter((m) => m.who !== "note").slice(-3).map((m) => new Date(m.at).getTime() || 0) ?? []);

  /** The last words in this space, from either side: { card, at }. A short answer is to them. */
  const lastSaid = () => [...outbox.filter((m) => homeOf(m.card) === space), ...inSpace(space).map((t) => ({ card: t.card ?? "", at: lately(t.card ?? "") }))].reduce((a, b) => (a && a.at > b.at ? a : b), null);
  let answering = null; // the same, when the owner began to write: it must not move under the finger

  /** What the words in the box are about. In the chat only things of the space on the
   *  screen are guessed; from the home view all of them. */
  function aim() {
    if (!carded) return "";
    if (aimed !== null) return aimed;
    const all = matters();
    const number = longer && box.value.toUpperCase().match(/C\d{4}-\d{1,6}/)?.[0];
    if (number && !all.some((t) => t.id === number)) return number; // the laptop knows if there is one
    return aimOf(box.value, inView ? all.filter((t) => homeOf(t.id) === space) : all, answering ?? lastSaid(), Date.now(), all) || (inView ? space : "");
  }

  /** What can be talked about: the list, and what was talked about, done or not. */
  const matters = () => [...new Set([...things.map((t) => t.id), ...cards.keys()])].filter((id) => CARD.test(id) && id.startsWith("C")).map((id) => ({ id, title: titleOf(id) }));

  /** Android closes pages in the background: what was chosen comes back with the draft. */
  const keepAim = () => sample || store(KEYS.aim, aimed !== null || answering ? { aimed, answering } : null);

  function aimAt(card) {
    if (inView) visit(homeOf(card));
    aimed = card;
    keepAim();
    dock();
    box.focus();
  }

  function visit(id) {
    if (id === space) return;
    space = id;
    answering = null;
    if (aimed !== null && homeOf(aimed) !== id) aimed = null;
    mix = null;
    keepAim();
    if (!sample) store(KEYS.space, id || null);
    draw(true);
    if (inView) toEnd();
  }

  // --- what is kept on the phone ------------------------------------------------------

  // Another tab or the installed app may be open too. The copy on the phone is the truth:
  // every change starts from it and is written at once, so none undoes another's.
  let kept = false; // false: the phone does not store, only this page knows
  function sync() {
    if (sample || !kept) return;
    outbox = cleanOutbox(stored(KEYS.outbox));
    answers = openAnswers(stored(KEYS.answers), outbox, Date.now());
  }
  function keep() {
    if (sample) return;
    const write = () => store(KEYS.outbox, outbox) && store(KEYS.answers, answers);
    if (!write()) store(KEYS.talk, null); // full: what is not sent yet matters more
    kept = write();
    if (!kept && outbox.length) tell("手機存不下了，送出前先別關掉小窗。");
  }
  function recall() {
    if (sample) return;
    outbox = cleanOutbox(stored(KEYS.outbox));
    answers = openAnswers(stored(KEYS.answers), outbox, Date.now());
    keep(); // finds out whether the phone stores at all
    const copy = stored(KEYS.talk);
    const whole = (t) => Array.isArray(t?.messages) && Array.isArray(t.waiting);
    const quiet = { busy: false, run: "", saying: "" };
    if (whole(copy)) {
      const { others, ...mine } = copy;
      talk = { ...mine, ...quiet };
      for (const t of Array.isArray(others) ? others : []) if (whole(t) && CARD.test(t.card)) cards.set(t.card, { ...t, ...quiet });
    }
    const last = stored(KEYS.space);
    if (typeof last === "string") space = last;
    const draft = stored(KEYS.draft);
    if (typeof draft === "string") box.value = draft;
    const to = stored(KEYS.aim);
    if (!box.value && !stored(KEYS.shots)) return;
    if (CARD.test(to?.aimed) || to?.aimed === "") aimed = to.aimed;
    if (box.value && typeof to?.answering?.card === "string" && Number.isFinite(to.answering.at)) answering = to.answering;
  }
  /** Not the owner any more: nothing said here stays on this phone. */
  function forget() {
    hush();
    era++;
    voice.cancel();
    stopReading();
    on = false;
    talk = null;
    cards.clear();
    known.clear();
    things = [];
    [space, aimed, answering, mix] = ["", null, null, null];
    outbox = [];
    answers = {};
    box.value = "";
    shots = [];
    photos.forget();
    showShots();
    for (const key of Object.values(KEYS)) store(key, null);
    rows.clear();
    $("talk").replaceChildren();
    draw();
  }

  // --- listening ----------------------------------------------------------------------

  function hush() {
    source?.close();
    source = null;
    live = false;
    clearTimeout(timer);
  }

  function listen() {
    if (!on || document.visibilityState !== "visible") return;
    if (sample) return [sample, ...(sample.others ?? [])].forEach((t) => picture(t));
    leaving = null;
    hush();
    heard = Date.now();
    const mine = (source = new EventSource(`api/chat?cards=1&shown=${shown}`));
    const hear = (name, act) =>
      mine.addEventListener(name, (e) => {
        if (mine !== source) return;
        heard = Date.now();
        act(JSON.parse(e.data));
      });
    const failed = () => {
      if (mine !== source) return;
      hush();
      fails++;
      // 1, 2, 4 ... 30 s, and never two phones in step.
      timer = setTimeout(listen, Math.min(30_000, 500 * 2 ** fails) * (0.75 + Math.random() / 2));
      draw();
    };
    hear("talk", (t) => {
      live = wasLive = true;
      fails = 0;
      picture(t);
    });
    hear("say", (s) => {
      const t = s.card ? cards.get(s.card) : talk;
      if (!t) return;
      t.saying = (s.anew ? "" : t.saying) + s.add;
      t.run = s.run;
      t.busy = true;
      soon();
    });
    hear("lost", ({ id }) => lost.add(id));
    hear("beat", () => {});
    hear("away", failed);
    mine.addEventListener("error", failed);
  }

  function picture(t) {
    const card = t.card ?? "";
    mix = null;
    if (card) cards.set(card, t);
    else {
      talk = t;
      // Those the laptop does not follow any more would never change again.
      for (const id of cards.keys()) if (t.cards && !t.cards.includes(id)) cards.delete(id);
    }
    if (t.run !== stopping.get(card)) stopping.delete(card);
    if (slow.has(card)) slow.get(card).at = 0; // something changed there: try again
    sync();
    const waiting = delivered(outbox, t);
    const some = waiting.length < outbox.length;
    outbox = notSeen(waiting);
    keep();
    if (some) tidy();
    if (!sample && talk) {
      const small = (x, most) => ({ ...x, more: x.more || x.messages.length > most, messages: x.messages.slice(-most).map((m) => (m.text.length > 4000 ? { ...m, text: m.text.slice(0, 4000), cut: true } : m)) });
      store(KEYS.talk, { ...small(talk, KEEP), others: [...cards.values()].map((x) => small(x, KEEP_CARD)) });
    }
    pump();
    draw();
    readNew(t);
  }

  /** Each message by what goes on in its own conversation. */
  const notSeen = (all) => all.flatMap((m) => missing([m], of(m.card)?.busy, lost, Date.now()));

  /** Reads what the chief said since the last picture. Nothing old: not when the page opens,
   *  comes back to the front, or loads earlier words. */
  function readNew(t) {
    const known = heardOf.get(t.card ?? "");
    if (known && ["opening", "on"].includes(voice.state())) return void (held = true); // the microphone would hear it
    const fresh = known ? saidSince(t.messages, known) : [];
    heardOf.set(t.card ?? "", new Set([...(known ?? []), ...t.messages.map((m) => m.id).filter(Boolean)]));
    if (talking) return; // converse() reads, while the answer is still being written
    const quiet = hushed.has(t.card ?? "");
    if (quiet && fresh.length) skipped.add(t.card ?? "");
    if (quiet && !t.busy && skipped.delete(t.card ?? "")) hushed.delete(t.card ?? ""); // all of that answer has come
    if (quiet) return;
    if (reads === "all" || (reads === "spoken" && byVoice)) for (const m of fresh) reader.read(aloud(m.text));
  }

  /** The owner turns to something else: what is being read stops. */
  function moveOn(spoken) {
    reader.quiet();
    byVoice = spoken;
    hushed.clear();
    skipped.clear();
    if (talking || reads === "all" || (reads === "spoken" && spoken)) wake();
  }

  /** The page is not looked at any more: what comes until it is again counts as old. */
  function stopReading() {
    reader.quiet();
    heardOf.clear();
    held = false;
  }

  // --- sending ------------------------------------------------------------------------

  const newId = () => [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");

  function put(text, hold = 0, id = newId(), count = 0, card = "") {
    const now = Date.now();
    const m = { id, text, photos: count, at: now, state: "wait", hold: hold && now + hold, why: "", session: null, tried: 0, taken: 0, later: 0, twice: false, card };
    sync();
    outbox = [...outbox, m];
    keep();
    pump();
    draw(true);
    return m.id;
  }

  const change = (id, to) => {
    sync();
    outbox = outbox.flatMap((m) => (m.id === id ? to(m) : [m]));
    keep();
  };

  /** Hands over one message at a time, only on an open connection: the same picture that
   *  gives the conversation's number will show whether it arrived. */
  async function pump() {
    clearTimeout(pumpTimer);
    const now = Date.now();
    sync();
    const old = askOld(outbox, now);
    const asks = old.some((m, i) => m !== outbox[i]);
    outbox = old;
    if (asks) keep();
    if (sample) return pretend();
    if (sending || !talk) return;
    const held = outbox.filter((m) => m.state === "wait" && m.hold > now);
    const taken = outbox.filter((m) => m.state === "sent");
    const wake = [...held.map((m) => m.hold), ...[...slow.values()].map((s) => s.at), ...taken.map((m) => m.taken + UNSEEN_MS + 100)].filter((t) => t > now);
    if (wake.length && !leaving) pumpTimer = setTimeout(check, Math.min(...wake) - now + 20);
    if (!live && !leaving) return;
    // A new conversation keeps only one of several. The next picture of it comes back here.
    const blocked = (x) => (!of(x.card).session && taken.some((y) => y.card === x.card)) || slow.get(x.card)?.at > now || photosWait(x);
    const m = nextToSend(live ? outbox : outbox.filter((x) => leaving.has(x.id)), now, blocked);
    if (!m) return;
    sending = m.id;
    const ready = { ...m, session: m.session ?? of(m.card).session, tried: m.tried || now };
    change(m.id, () => [ready]);
    const body = { id: m.id, text: m.text, session: ready.session, ...(m.card && { card: m.card }) };
    // They are gone when the browser cleaned up: better to ask than to send half.
    const all = m.photos ? await photos.get(m.id).then((some) => Promise.all(some.map(async (b) => ({ name: b instanceof File && b.name, data: await base64(b) })))).catch(() => null) : [];
    if (all?.some((f) => f.name === false)) body.photos = all.filter((f) => f.name === false).map((f) => f.data);
    if (all?.some((f) => f.name !== false)) body.files = all.filter((f) => f.name !== false);
    let why = all === null ? "away" /* not readable now, try again */ : all.length !== m.photos ? "lostphoto" : await hand("send", body, Boolean(leaving) && !m.photos && m.text.length < 15_000);
    sending = "";
    if (why === "owner") return changed("owner");
    // Each try begins connected, and still it does not get through: do not spend mobile data for hours.
    heavy = { id: m.id, n: m.photos && why === "away" ? (heavy.id === m.id ? heavy.n : 0) + 1 : 0 };
    if (heavy.n >= HEAVY) [why, heavy.n] = ["slow", 0];
    change(m.id, (x) => [afterTry(x, why, Date.now())]);
    const waits = why === "away"; // the line; else only this conversation takes nothing now
    tries = waits ? tries + 1 : 0;
    if (["later", "busy"].includes(why)) {
      const n = (slow.get(m.card)?.n ?? 0) + 1;
      slow.set(m.card, { n, at: Date.now() + Math.min(30_000, 500 * 2 ** n) });
    } else if (!waits) slow.delete(m.card);
    if (waits && leaving) leaving = null;
    else if (waits) pumpTimer = setTimeout(pump, Math.min(30_000, 500 * 2 ** tries));
    else pump();
    draw();
  }

  /** Photos that arrive during an answer would reach the model as file names only. */
  const photosWait = (m) => m.photos > 0 && (of(m.card).busy || of(m.card).waiting.length > 0 || outbox.some((x) => x.state === "sent" && x.card === m.card));

  /** Something may be overdue, although the laptop said nothing new. */
  function check() {
    sync();
    if (live && talk) outbox = notSeen(outbox);
    keep();
    pump();
    draw();
  }

  async function hand(what, body, last = false) {
    const said = JSON.stringify(body);
    try {
      const res = await fetch(`api/chat/${what}`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" },
        body: said, keepalive: last, signal: AbortSignal.timeout(body.photos || body.files ? 120_000 + said.length / 100 : 20_000),
      });
      if (res.status === 403) return "owner";
      const { why } = await res.json();
      return typeof why === "string" ? why : "away";
    } catch {
      return "away"; // not known whether it arrived: the same id goes again
    }
  }

  const post = (path, body, ms) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" }, body: JSON.stringify(body), signal: AbortSignal.timeout(ms) });
  /** An answer will be read: the owner's own voice may have to load, so it starts now. */
  const wake = () => ownVoice(voiceName) && post("api/chat/wake", { voice: voiceName }, 5000).catch(() => {});
  const reader = makeReader({
    changed: () => dock(),
    failed(text) {
      if (talking) endTalk();
      tell(text);
    },
    async fetched(text) {
      const res = await post("api/chat/aloud", { text, voice: voiceName }, 12_000);
      const { sound } = await res.json();
      return sound ? Uint8Array.from(atob(sound), (c) => c.charCodeAt(0)).buffer : null;
    },
  });
  const voice = makeVoice({
    stays: () => Boolean(talking),
    barged(yes) {
      if (!talking) return voice.cancel();
      if (!yes) return void (talking.wrong = 2); // it does not try again and again
      talking.cut = true;
      reader.hold(); // for now: what was said decides
    },
    warm() {
      if (Date.now() - warmed < 90_000) return; // it stays ready for two minutes
      warmed = Date.now();
      post("api/chat/ready", {}, 60_000).catch(() => {});
    },
    async hear(sound) {
      warmed = Date.now();
      try {
        const res = await fetch("api/chat/hear", {
          method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" },
          body: JSON.stringify({ sound: await base64(new Blob([sound])) }), signal: AbortSignal.timeout(150_000),
        });
        if (res.status === 403) {
          changed("owner");
          return { why: "owner" };
        }
        return await res.json();
      } catch {
        return { why: "away" };
      }
    },
    done(text, tapped) {
      if (talking?.cut) {
        const wish = meant(text, reader.lately());
        if (!wish) return tapped ? goOn() : endTalk(); // not tapped: a call came in
        talking.cut = false;
        reader.quiet();
        if (wish === "wait") return listenOn();
      } else if (talking && dreamt(text)) return unheard("unheard");
      else if (doubt !== null && !meant(text, doubt)) return; // the page was put away over a noise
      const alone = !box.value.trim() && !shots.length; // else something else would go too
      box.value = [box.value, text].filter(Boolean).join("\n");
      dictated = true;
      typed();
      if (talking) {
        if (!alone || !tapped) return endTalk(); // a call or the time limit ended it: not meant yet
        talking.missed = 0;
        const id = submit();
        if (id) Object.assign(talking, { id, card: sentTo, said: 0, since: Date.now(), wrong: 0 });
        else endTalk();
        if (id) went();
      } else if (handsfree && tapped === true && alone) submit(); // "auto" was for a conversation
    },
    failed: unheard,
    changed: () => {
      if (voice.state() === "opening") doubt = null;
      dock();
      if (!held || ["opening", "on"].includes(voice.state())) return;
      held = false;
      for (const t of every()) readNew(t);
    },
  });

  function unheard(why) {
    if (talking?.cut && ["quiet", "unheard"].includes(why)) {
      voice.cancel();
      return goOn();
    } // else the laptop did not get it: maybe somebody meant it, so the recording is kept
    if (talking && ["quiet", "unheard"].includes(why) && ++talking.missed < 3) {
      voice.cancel();
      tell("沒聽清楚，再說一次。");
      return void listenOn();
    }
    endTalk();
    tell(UNHEARD[why] ?? UNHEARD.away);
  }

  // --- a conversation by voice: it listens, sends, reads the answer and listens again -------

  let talkTimer = 0;
  let awake = null; // keeps the screen on

  function startTalk() {
    if (talking || voice.state()) return;
    reader.quiet();
    reader.wake(); // this is the tap that lets the page speak and hear from here on
    if (!reader.able()) return tell("這支手機沒有自己的中文聲音，不能用說的對話。");
    talking = { card: "", id: "", said: 0, since: 0, missed: 0, cut: false, wrong: 0 };
    talkTimer = setInterval(converse, 200);
    navigator.wakeLock?.request("screen").then((lock) => (talking ? (awake = lock) : lock.release())).catch(() => {});
    listenOn();
  }

  function listenOn() {
    if (!talking) return;
    talking.id = "";
    talking.cut = false;
    reader.quiet(); // it has read all; what it hears now is not itself
    voice.start(makeListener(pause));
    wake();
  }

  /** Nobody meant to cut in: it goes on with the sentence it was at. */
  function goOn() {
    talking.cut = false;
    talking.wrong++;
    reader.go();
    dock();
  }

  /** What was said until now stays; an answer that is on its way still comes, unread. */
  function endTalk() {
    if (!talking) return;
    const { id, card } = talking;
    doubt = talking.cut ? reader.lately() : null;
    const t = id && of(card);
    if (id && (!t || t.busy || t.messages.at(-1)?.who !== "them")) hushed.add(card); // else it is read again from the start
    talking = null;
    clearInterval(talkTimer);
    awake?.release().catch(() => {});
    awake = null;
    reader.quiet();
    voice.release();
    dock();
  }

  /** Reads what there is of the answer, sentence by sentence; after the last one it listens. */
  function converse() {
    if (!talking?.id || voice.state()) return;
    // Twice in vain is enough: a noisy place must not cut an answer into pieces.
    if (barge && talking.wrong < 2 && reader.sounds()) {
      const loud = makeWatcher(talking.wrong);
      // Between two sounds it learns nothing: silence is not how loud its own voice is.
      voice.watch((level) => barge && reader.sounds() && loud(level), makeListener(pause, true));
    }
    const { id, card } = talking;
    const waits = outbox.find((m) => m.id === id);
    if (waits?.state === "ask") {
      endTalk();
      return tell("這句沒送到，對話先停在這裡。");
    }
    const t = of(card);
    const at = t?.messages.findLastIndex((m) => m.sent === id) ?? -1;
    if (at < 0) return;
    const after = t.messages.slice(at + 1).filter((m) => m.who === "them");
    const whole = [...after.map((m) => m.text), t.saying].filter((x) => x?.trim()).join("\n");
    const busy_ = t.busy || t.waiting.length > 0;
    const pieces = busy_ ? aloudSoFar(whole) : aloud(whole);
    if (pieces.length > talking.said) {
      reader.read(pieces.slice(talking.said));
      if (talking) talking.said = pieces.length;
    } else if (!busy_ && !reader.reading()) {
      // The end, or the moment before it begins; without an answer it does not wait for ever.
      if (after.some((m) => m.failed)) {
        endTalk();
        return tell("剛才沒有回成，對話先停在這裡。");
      }
      if (after.length || Date.now() - talking.since > 10_000) listenOn();
    }
  }

  /** The page is going away. An answer that waits for "undo" was meant: send it now, and
   *  what else waits after it, for as long as the phone lets a hidden page work. */
  function leave() {
    endTalk();
    stopReading();
    voice.leave(); // what was said until now counts
    const now = Date.now();
    sync();
    outbox = outbox.map((m) => (m.hold > now ? { ...m, hold: 0 } : m));
    keep();
    leaving = live ? new Set(outbox.filter((m) => m.state === "wait").map((m) => m.id)) : null;
    hush();
    pump();
  }

  async function stop(card = aim()) {
    // The button turns into "stop" once the words are gone: a double tap is not a wish.
    const t = of(card);
    if (!t?.busy || stopping.has(card) || Date.now() - sentAt < 700) return;
    stopping.set(card, t.run || "?");
    reader.quiet();
    hushed.add(card);
    draw();
    if (sample) {
      Object.assign(t, { busy: false, run: "", saying: "" });
      stopping.delete(card);
      return draw();
    }
    const why = await hand("stop", { ...(t.run && { run: t.run }), ...(card && { card }) });
    if (why) {
      stopping.delete(card);
      hushed.delete(card);
      tell("沒停下來，再按一次試試。");
    }
    draw();
  }

  // --- answers to what waits for the owner ----------------------------------------------

  function answer(need, choice) {
    moveOn(false);
    const message = put(sayLine(need, choice), undoable ? UNDO_MS : 0, newId(), 0, carded && CARD.test(need.card) ? need.card : "");
    answers = { ...answers, [need.id]: { choice, message, at: Date.now() } };
    keep();
    told = "";
    draw();
  }

  /** What became of the answer to one card: null, or { choice, text, undo }. */
  function answered(need) {
    const a = answers[need.id];
    if (!a) return null;
    const m = outbox.find((x) => x.id === a.message);
    if (!m || m.state === "sent") return { choice: a.choice, text: `已經告訴${chief}，正在處理。` };
    if (m.state === "ask") return { choice: a.choice, text: "沒送出去，到聊天看看。", ask: true };
    if (m.hold > Date.now()) return { choice: a.choice, text: "馬上送出…", undo: () => undo(m.id) };
    return { choice: a.choice, text: live ? "正在送…" : "連上筆電就送出。", undo: m.tried ? null : () => undo(m.id) };
  }

  /** Takes back what was not handed over yet; false when it is too late. */
  function undo(id) {
    sync();
    const free = outbox.some((m) => m.id === id && !m.tried);
    if (free) drop(id);
    else draw();
    return free;
  }

  function drop(id) {
    change(id, () => []);
    photos.drop(id);
    answers = Object.fromEntries(Object.entries(answers).filter(([, a]) => a.message !== id));
    keep();
    draw();
    changed();
  }

  // --- the screen ---------------------------------------------------------------------

  const { rich } = makeRich(h);

  const chip = (name) => h("span", { class: "file" }, name);

  /** Without the lines that name a file to attach: OpenClaw takes them out a moment later. */
  const plain = (text) => text.replace(/(?:(?:^|\n)[ \t]*MEDIA:[^\n]*\s*)+$/, "");
  const weigh = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n ? `${Math.ceil(n / 1000)} KB` : "");
  const addressOf = (card, g) => `api/file?${new URLSearchParams({ card, id: g.file })}`;

  /** A tap on something said: pin or copy just that paragraph. Selecting words, links and
   *  what else can be pressed work as always. */
  function touched(e, m) {
    const row = e.currentTarget.parentElement;
    const piece = e.target.closest("p, li, h3, h4, h5, h6, td, th, pre, blockquote");
    const had = row.querySelector(".piece");
    if (e.target.closest("a, button, summary, .small") || !document.getSelection().isCollapsed) return;
    for (const x of document.querySelectorAll(".piece")) x.classList.remove("piece");
    for (const x of document.querySelectorAll(".touch")) x.remove();
    if (!piece || !e.currentTarget.contains(piece) || had === piece) return;
    const text = piece.innerText.trim();
    if (!text) return;
    piece.classList.add("piece");
    const say = h("span", { class: "small", role: "status" });
    const card = m.card ?? "";
    const pinned = pins.find(card, m.id, text);
    const pin = h("button", { class: "act", onclick: async () => {
      pin.disabled = true;
      const why = await (pinned ? pins.drop(pinned.id) : pins.add({ id: newId(), card, message: m.id, session: m.session ?? of(card)?.session ?? "", who: m.who, said: m.at, text }));
      pin.hidden = !why;
      pin.disabled = false;
      say.textContent = why || (pinned ? "拿下了" : "釘住了，在右上角的放大鏡裡");
    } }, pinned ? "拿下" : "釘住");
    const copy = h("button", { class: "act", onclick: async () => {
      try {
        await navigator.clipboard.writeText(text);
        say.textContent = "複製了";
      } catch {
        say.textContent = "複製不了，長按那句就能選起來";
      }
    } }, "複製");
    const acts = h("div", { class: "acts touch" }, m.id && m.at && pin, copy, say);
    row.append(acts);
    acts.scrollIntoView({ block: "nearest" });
  }

  /** A file the chief made: a picture to look at, anything else to save and open. */
  function given(card, g, back) {
    const words = [g.name, weigh(g.size)].filter(Boolean).join("，");
    if (sample) return chip(words);
    if (!g.file) return chip(`${g.name}（送不過來，${g.large ? "可能太大" : `請${chief}換成 PDF 或壓縮檔`}）`);
    const src = addressOf(card, g);
    const link = h("a", { class: "file", href: src, download: g.name }, `打開 ${words}`);
    if (!g.image) return link;
    const img = h("img", { src, alt: g.name, loading: "lazy" });
    const show = h("button", { class: "picture", onclick: () => look(src, link, back) }, img);
    img.addEventListener("error", () => show.replaceWith(chip(`${words}（現在看不到）`)));
    return show;
  }

  /** What waits to be sent with a message: photos to look at, other files by name. */
  function pieces(m) {
    if (!m.photos) return null;
    const names = h("div", { class: "files" });
    photos.get(m.id).then((all) => names.append(...all.filter((b) => b instanceof File).map((b) => chip(b.name))), () => {});
    return [pictures(m.id, m.photos, true), names];
  }

  /** Photos of a message. Those sent from this phone are shown, others only counted. */
  function pictures(id, count, own = false) {
    if (!count) return null;
    const list = h("div", { class: "shots" });
    photos.addresses(id).then((all) => {
      if (all.length) list.replaceChildren(...all.map((src, i) => h("button", { onclick: () => look(src), "aria-label": `看第 ${i + 1} 張照片` }, h("img", { src, alt: "" }))));
      else if (own) list.remove(); // only other files
      else list.replaceWith(h("p", { class: "small" }, `${count} 張照片，從別的地方送的，在這裡看不到`));
    });
    return list;
  }

  function rowOf(m) {
    if (m.who === "line") return h("li", { class: "break" }, "新的對話");
    if (m.who === "note") return h("li", { class: "note" }, h("details", null, h("summary", null, gist(m.text, 40) || "自動訊息"), h("p", null, m.text)));
    const names = m.names ?? []; // not in what an older version kept
    const gifts = m.given ?? [];
    const extra = [m.who !== "them" && m.files > names.length && `附了 ${m.files} 個檔案`, m.who === "them" && m.photos + m.files > gifts.length && "有檔案在筆電上，這裡打不開", m.cut && "後面太長，沒有顯示", m.failed && "這次回覆中途出錯了"].filter(Boolean);
    return h("li", { class: m.who }, h("div", { class: "bubble", onclick: (e) => touched(e, m) }, m.who !== "them" && pictures(m.sent, m.photos), gifts.length > 0 && h("div", { class: "files" }, gifts.map((g) => given(m.card ?? "", g))), names.length > 0 && h("div", { class: "files" }, names.map(chip)), m.who === "me" ? m.text && h("p", null, m.text) : rich(plain(m.text)), extra.map((x) => h("p", { class: "small" }, x))));
  }

  function outRow(m) {
    const say = m.state === "ask" ? WHY[m.why] ?? WHY.refused : m.state === "sent" ? "已送出" : m.hold > Date.now() ? "馬上送出…" : live && talk && photosWait(m) ? "總管回完這句，附件就送出" : live ? "正在送…" : "連上筆電就送出";
    const go = (act) => () => {
      act();
      changed();
    };
    const edit = go(async () => {
      if (adding && m.photos) return tell("正在準備附件，等一下再改。");
      const then = era;
      const back = m.photos ? await photos.get(m.id) : [];
      if (era !== then) return;
      if (back.length + shots.length > MAX_PHOTOS) return tell(`一次最多 ${MAX_PHOTOS} 個附件，先送出或拿掉現在選的。`);
      if (weight([...back, ...shots]) > MAX_ALL) return tell("加起來超過 18 MB，先送出或拿掉現在選的。");
      if (m.state !== "ask" && !undo(m.id)) return;
      box.value = [m.text, box.value].filter(Boolean).join("\n");
      if (m.why !== "nocard") aimed = carded ? m.card : null;
      drop(m.id);
      if (back.length) setShots([...back, ...shots]);
      typed();
      box.focus();
    });
    const resend = go(async () => {
      const id = newId();
      const then = era;
      const mine = m.photos ? await photos.get(m.id) : [];
      if (era !== then) return;
      moving.add(id);
      if (mine.length) await photos.put(id, mine); // in case it gets the new id
      change(m.id, (x) => {
        const next = again(x, Date.now(), id);
        for (const a of Object.values(answers)) if (a.message === m.id) a.message = next.id;
        return [next];
      });
      moving.delete(id);
      lost.delete(m.id);
      slow.delete(m.card);
      keep();
      pump();
      draw();
    });
    return h("li", { class: "me" }, h("div", { class: m.state === "ask" ? "bubble held" : "bubble" }, pieces(m), m.text && h("p", null, m.text)),
      h("p", { class: m.state === "ask" ? "small warn" : "small" }, say),
      m.state === "ask" && h("div", { class: "acts" },
        !["long", "bad", "lostphoto", "nocard"].includes(m.why) && h("button", { class: "act main", onclick: resend }, "再送一次"),
        h("button", { class: "act", onclick: edit }, "改一改"),
        h("button", { class: "act", onclick: () => drop(m.id) }, "不送了")),
      m.state === "wait" && !m.tried && h("button", { class: "act plain", onclick: edit }, "收回來改"));
  }

  const atEnd = () => innerHeight + scrollY >= document.documentElement.scrollHeight - 90;
  const toEnd = () => scrollTo(0, document.documentElement.scrollHeight);

  let cutOff = false; // older words than those on the screen exist
  let mix = null; // the rows of the space on the screen; null: something changed, make them again

  /** Draws the conversation. The reader's place stays, unless they are at the newest words. */
  function draw(follow = false) {
    dock();
    const news_ = JSON.stringify([news()?.text, busy(), live, outbox.map((m) => [m.id, m.state, m.tried > 0, m.hold > Date.now()])]);
    if (news_ !== told) {
      told = news_;
      changed(); // only then: a card must not be replaced under the owner's finger
    }
    if (!inView) return;
    const stay = !follow && !atEnd();
    const list = $("talk");
    const first = stay && [...list.children].find((el) => el.dataset.id && el.getBoundingClientRect().bottom > 60);
    const place = first && { id: first.dataset.id, top: first.getBoundingClientRect().top };
    const out = [];
    const now = Date.now();
    let before = 0;
    const row = (id, was, make) => {
      let kept = rows.get(id);
      if (kept?.was !== was) {
        kept = { was, el: make() };
        kept.el.dataset.id = id;
        rows.set(id, kept);
      }
      out.push(kept.el);
    };
    const here = inSpace(space);
    let about = null; // the card of the row before
    /** Where the talk turns to another matter, its name stands above; tapping it opens it. */
    const turn = (id, card) => {
      if (card === about) return;
      if (about !== null || card !== space) {
        const name = titleOf(card);
        row(`of ${id}`, name, () => h("li", { class: "matter" }, card.startsWith("C") ? h("button", { onclick: () => open(card, titleOf(card)) }, name) : h("span", null, name)));
      }
      about = card;
    };
    // All of a space together are one chat: as many rows as one conversation would have.
    const all = mix ? [] : merged(here);
    if (!mix) cutOff = all.length > shown || here.some((t) => t.more);
    if (cutOff) row("more", String(shown), () => h("li", { class: "break" }, shown < SHOWN_MAX ? h("button", { class: "act", onclick: older }, "看更早的") : "更早的在 OpenClaw 裡看"));
    mix ??= all.slice(-shown).map((m, i) => {
      const pause = m.at && paused(before, m.at);
      before = m.at || before;
      return { m, pause, id: `${m.card}${m.id || `n${i}`}`, was: JSON.stringify(m) };
    });
    for (const { m, pause, id, was } of mix) {
      if (pause) row(`at ${id}`, clock(m.at, now), () => h("li", { class: "break" }, clock(m.at, now)));
      turn(id, m.card);
      if (m.gap && shown < SHOWN_MAX) row(`gap ${id}`, "", () => h("li", { class: "break" }, h("button", { class: "act plain", onclick: older }, "這裡更早的還沒顯示")));
      row(id, was, () => rowOf(m));
    }
    const mine = aim();
    for (const { card = "", saying, busy: on_, waiting } of here.toSorted((a, b) => (a.card === about) - (b.card === about))) {
      if (on_ || saying) turn(`saying${card}`, card);
      const other = card !== mine; // the big button stops only what is being talked about
      const halt = () => other && h("button", { class: "act plain", onclick: () => stop(card) }, "停止這個回覆");
      if (saying) {
        row(`saying${card}`, `${other}${saying}`, () => h("li", { class: "them", "aria-live": "off" }, h("div", { class: "bubble" }, rich(plain(saying))), halt()));
      } else if (on_) row(`saying${card}`, `${other}`, () => h("li", { class: "them" }, h("div", { class: "bubble dots", role: "status", "aria-label": `${chief}正在想` }, h("i"), h("i"), h("i")), halt()));
      for (const m of waiting) if (!outbox.some((o) => o.id === m.sent)) turn(`w${m.sent}`, card), row(`w${m.sent}`, m.text, () => h("li", { class: "me" }, h("div", { class: "bubble" }, pictures(m.sent, m.photos), (m.names ?? []).map(chip), m.text && h("p", null, m.text)), h("p", { class: "small" }, "排隊中，等這次回完")));
    }
    for (const m of outbox) if (homeOf(m.card) === space) turn(`o${m.id}`, m.card), row(`o${m.id}`, `${m.state}${m.why}${live}${m.tried > 0}${m.hold > now}${live && talk && photosWait(m)}`, () => outRow(m));
    if (!out.length) row("empty", String(live), () => h("li", { class: "break" }, talk ? "說點什麼吧，跟在電腦上是同一段對話。" : "正在打開對話…"));
    const now_ = new Set(out);
    for (const [id, r] of rows) if (!now_.has(r.el)) rows.delete(id);
    // Only what changed is touched, so that a selection or an open detail stays.
    for (const el of [...list.children]) if (!now_.has(el)) el.remove();
    out.forEach((el, i) => list.children[i] !== el && list.insertBefore(el, list.children[i] ?? null));
    if (place) {
      const el = [...list.children].find((x) => x.dataset.id === place.id);
      if (el) scrollBy(0, el.getBoundingClientRect().top - place.top);
    } else if (!stay) toEnd();
    read();
    dock();
  }

  /** Words come many times a second; the screen follows ten times a second. */
  function soon() {
    if (!tick) tick = setTimeout(() => { tick = 0; draw(); }, 100);
  }

  function older() {
    shown = Math.min(SHOWN_MAX, shown + 120);
    mix = null;
    listen();
  }

  const when = (m) => new Date(m.at).getTime() || 0;
  const busy = () => every().some((t) => t.busy);
  const wordOf = (t) => t.messages.findLast((m) => m.who === "them" && m.text.trim());
  const newest = (all) => all.filter(Boolean).reduce((a, b) => (a && when(a) > when(b) ? a : b), null);
  /** card -> the last word about it that the owner saw: { id, at }. By conversation, so that
   *  a card that moves to a project brings no old words as new ones. An older version kept
   *  the id of one. */
  const seenIn = () => {
    const seen = stored(KEYS.seen);
    return typeof seen === "string" ? { "": { id: seen, at: 0 } } : seen;
  };
  const START = "*"; // when this phone began to keep them: what is older is not news
  function sawIn(ids, shows = () => true) {
    const seen = seenIn() ?? { [START]: { id: "", at: Date.now() } };
    const more = {};
    for (const t of ids.flatMap(inSpace)) {
      const m = wordOf(t);
      if (m && shows(t, m) && seen[t.card ?? ""]?.id !== m.id) more[t.card ?? ""] = { id: m.id, at: when(m) };
    }
    if (Object.keys(more).length) store(KEYS.seen, { ...Object.fromEntries(Object.entries({ ...seen, ...more }).slice(-200)), ...(seen[START] && { [START]: seen[START] }) });
  }
  function read() {
    if (!inView || !mix || document.visibilityState !== "visible") return;
    const there = new Set(mix.map(({ m }) => JSON.stringify([m.card, m.id, m.at])));
    sawIn([space], (t, m) => there.has(JSON.stringify([t.card ?? "", m.id, m.at])));
  }
  /** The newest word in a space that the owner did not see, or null. */
  function unseen(id) {
    const seen = seenIn() ?? {};
    return newest(inSpace(id).map((t) => {
      const [m, was] = [wordOf(t), seen[t.card ?? ""] ?? seen[START]];
      return m && was?.id !== m.id && !(when(m) && when(m) <= was?.at) ? m : null;
    }));
  }
  /** What the chief said since the owner last looked, in a line, or null. */
  function news() {
    if (!on || !talk) return null;
    const all = ["", ...spaces.map((s) => s.id)];
    if (seenIn() === null && !sample) {
      // The first time, old words are not news.
      sawIn(all);
      return null;
    }
    const last = all.map((id) => ({ id, m: unseen(id) })).filter((x) => x.m).sort((a, b) => when(b.m) - when(a.m))[0];
    return last ? { text: gist(last.m.text), when: last.m.at && ago(last.m.at, Date.now()), space: last.id } : null;
  }

  /** The spaces, once there is a project. A dot: something new, or words that did not go out. */
  let spacesWere = "";
  function showSpaces() {
    const list = $("spaces");
    const here = space && !spaces.some((s) => s.id === space) ? [{ id: space, name: titleOf(space) }] : []; // not readable now
    const all = carded && (spaces.length || here.length) ? [{ id: "", name: "日常" }, ...spaces, ...here] : [];
    const dots = all.map(({ id }) => id !== space && Boolean(unseen(id) || outbox.some((m) => m.state === "ask" && homeOf(m.card) === id)));
    list.hidden = !all.length;
    const is = JSON.stringify([all, dots, space]);
    if (is === spacesWere) return;
    spacesWere = is;
    list.replaceChildren(...all.map((s, i) => h("button", { class: dots[i] ? "news" : "", "aria-pressed": String(s.id === space), "aria-label": dots[i] ? `${s.name}，有新的` : null, onclick: () => visit(s.id) }, s.name)));
    list.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  let said = "";
  let saidTimer = 0;
  function tell(text) {
    said = text;
    clearTimeout(saidTimer);
    saidTimer = setTimeout(() => { said = ""; dock(); }, 5000);
    dock();
  }

  /** The row at the bottom: always there, on both views. */
  function dock() {
    $("dock").hidden = !on;
    const empty = !box.value.trim() && !shots.length;
    const about = aim();
    const now_ = of(about);
    const stops = inView && Boolean(now_?.busy) && empty && !adding;
    $("aim").hidden = !carded || !(inView || !empty);
    $("aim-off").hidden = !about.startsWith("C");
    const where = `歸到：${titleOf(about)}`;
    if ($("aim-to").textContent !== where) $("aim-to").textContent = where;
    if (inView) showSpaces();
    const send = $("send");
    const ear = voice.state();
    const act = { opening: "heard", on: "heard", hearing: "heard", kept: "again" }[ear] ?? (talking ? "talk" : stops ? "stop" : empty && mouth && !adding ? "talk" : "send");
    if (act === "talk" && send.dataset.act !== "talk") {
      // The button was "send" or "stop" a moment ago: a double tap is no wish to speak.
      talkAt = Date.now() + 600;
      setTimeout(dock, 620);
    }
    send.dataset.act = act;
    send.setAttribute("aria-label", { heard: "說完了", again: "再聽一次", stop: "停止回覆", talk: "用說的", send: "送出" }[act]);
    $("ear").hidden = !ear && !talking;
    $("talk-on").hidden = act !== "talk" || Boolean(talking);
    $("talk-on").disabled = !live || Date.now() < talkAt;
    $("ear-off").setAttribute("aria-label", talking ? "結束對話" : "不要這段錄音");
    $("dock").querySelector(".write").classList.toggle("hears", Boolean(ear || talking));
    const said_ = { opening: "正在開麥克風…", on: `${duration(voice.seconds())}${voice.seconds() > HEAR_MAX_S - 20 ? `，最多 ${HEAR_MAX_S / 60} 分鐘` : ""}`, hearing: "正在聽寫…", kept: "錄音還在" }[ear] ?? (talking ? (reader.reading() ? barge && talking.wrong < 2 ? "正在說，直接開口就能插話" : "正在說，按麥克風可以插話" : `${chief}正在想…`) : "");
    if ($("ear-line").textContent !== said_) $("ear-line").textContent = said_;
    $("ear-level").hidden = ear !== "on";
    $("ear-level").style.setProperty("--level", Math.min(1, voice.level() * 6).toFixed(2));
    // Without the answer's name, stopping would also throw away what waits behind it.
    send.disabled = ear ? ear === "opening" || ear === "hearing" : act === "talk" ? !talking && (!live || Date.now() < talkAt) : stops ? stopping.has(about) || (!live && !sample) || (!now_.run && now_.waiting.length > 0) : empty || adding > 0;
    const long = box.value.length > MAX_SEND * 0.9 && `${box.value.length} / ${MAX_SEND} 字`;
    const line = said || (adding && "正在準備附件…") || long || (inView && !live && !sample ? (wasLive || fails ? "連不到筆電。話可以先打，連上就送。" : "正在連筆電…") : "");
    $("line").hidden = !line;
    if ($("line").textContent !== line) $("line").textContent = line;
    $("quiet").hidden = !reader.reading() || Boolean(talking);
    $("quiet").textContent = reader.waits() ? "開始唸" : "停止唸";
    $("down").hidden = !inView || atEnd();
    document.documentElement.style.setProperty("--dock", on ? `${$("dock").offsetHeight}px` : "0px");
  }

  const duration = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  function typed() {
    if (!box.value) dictated = false;
    if (!box.value && answering && !shots.length) aimed = null; // emptied by hand: a new start
    answering = box.value ? answering ?? lastSaid() ?? { card: "", at: 0 } : null;
    keepAim();
    if (!sample) store(KEYS.draft, box.value || null);
    dock(); // first: a hidden box has no height to measure
    fit();
  }

  /** The box is as high as its words. New browsers do that alone (field-sizing in app.css). */
  function fit() {
    if (CSS.supports("field-sizing", "content") || !box.offsetParent) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, innerHeight * 0.35)}px`;
  }

  // --- photos ---------------------------------------------------------------------------

  const moving = new Set(); // ids whose photos are kept before their message is
  const tidy = () => sample || photos.tidy(() => new Set([...outbox, ...(stored(KEYS.outbox) ?? [])].map((m) => m.id).concat(stored(KEYS.shots), shotsId, ...moving)));
  const weight = (some) => some.reduce((n, b) => n + b.size, 0);

  function showShots() {
    const list = $("shots");
    list.hidden = !shots.length;
    for (const img of list.querySelectorAll("img")) URL.revokeObjectURL(img.src);
    list.replaceChildren(...shots.map((b, i) => h("li", null, b instanceof File ? chip(b.name) : h("img", { src: URL.createObjectURL(b), alt: `第 ${i + 1} 張` }),
      h("button", { class: "round", "aria-label": b instanceof File ? `拿掉 ${b.name}` : `拿掉第 ${i + 1} 張`, onclick: () => setShots(shots.filter((x) => x !== b)) }, h("span", null, "×")))));
    dock();
  }

  async function setShots(all) {
    // Every choice gets a new id, so what is kept under one never changes: another open
    // copy that shows this id shows, and sends, exactly these photos.
    const old = shotsId === stored(KEYS.shots) ? shotsId : ""; // else sent or changed there
    const id = (shotsId = newId());
    shots = all;
    showShots();
    if (sample) return void photos.put(id, all);
    store(KEYS.shots, all.length ? id : null);
    const safe = !all.length || (await photos.put(id, all));
    if (old) await photos.drop(old);
    if (!safe && shots === all) tell("手機存不下附件，送出前先別關掉小窗。");
  }

  /** From the picker, the clipboard or another app. Gives what to say about those left out. */
  async function add(files) {
    const mine = era;
    const some = [...files].slice(0, Math.max(0, MAX_PHOTOS - shots.length));
    adding++;
    dock();
    const small = [];
    let bad = 0;
    let large = 0;
    for (const f of some) { // one by one: large photos need memory
      const b = await ready(f).catch((e) => (e.message === "large" ? "large" : null));
      if (b === "large" || (b && weight([...shots, ...small, b]) > MAX_ALL)) large++;
      else if (!b) bad++;
      else small.push(b);
    }
    adding--;
    if (era !== mine) return "";
    // Others may have come meanwhile.
    const light = [];
    for (const b of small) if (weight([...shots, ...light, b]) <= MAX_ALL) light.push(b);
    large += small.length - light.length;
    const fit = light.slice(0, Math.max(0, MAX_PHOTOS - shots.length));
    const over = files.length - bad - large - fit.length;
    const word = [...files].every((f) => f.type.startsWith("image/")) ? "張照片" : "個附件";
    dock();
    if (fit.length) await setShots([...shots, ...fit]);
    return [fit.some((b) => b.raw) && "有圖片在這支手機上縮不了，會原樣送，連同拍攝時間和位置。", bad && `${bad} ${word[0]}打不開，沒有加進來。`, large && `${large} 個太大，沒有加進來。一個最多 10 MB（縮不了的圖 6 MB），一次共 18 MB。`, over && `一次最多 ${MAX_PHOTOS} ${word}，${over} ${word[0]}沒有加進來。`].filter(Boolean).join("");
  }

  const chosen = (files) => add(files).then((note) => note && tell(note));

  /** What another app shared goes into the box, never out by itself. */
  async function takeShared() {
    const mine = era;
    if (!on || sample) return;
    const notes = [];
    await photos.shared(async (one) => {
      if (era !== mine) return;
      if (!one) return void notes.push("有一份分享讀不出來，請再分享一次。");
      const { text, files } = one;
      if (text && !box.value.includes(text)) box.value = [box.value, text].filter(Boolean).join("\n");
      typed();
      notes.push(await add(files), "分享的內容放好了，加句話再送出。");
    });
    if (notes.length && era === mine) tell([...new Set(notes)].join(""));
  }

  let sentTo = ""; // the card of the last message
  function submit() {
    const text = box.value.trim();
    if ((!text && !shots.length) || adding) return;
    if (text.length > MAX_SEND) return tell(WHY.long);
    sentAt = Date.now();
    moveOn(dictated);
    dictated = false;
    // The photos are kept under the id that the message gets now, so nothing has to be
    // copied: in one step it is no draft any more, and waits to be sent.
    const count = shots.length;
    if (sample) named = shots.filter((b) => b instanceof File).map((b) => b.name);
    adds(false);
    const id = count && shotsId === stored(KEYS.shots) ? shotsId : newId();
    if (count && id !== shotsId) photos.put(id, shots);
    const card = (sentTo = aim());
    aimed = answering = null; // the next words follow this matter by themselves
    visit(homeOf(card));
    put(text, 0, id, count, card);
    if (count) {
      if (id === shotsId) store(KEYS.shots, null);
      shots = [];
      shotsId = "";
      showShots();
      tidy();
    }
    box.value = "";
    typed();
    return id;
  }

  // --- the preview: no laptop, one made-up answer -------------------------------------------

  let named = []; // names of the files in the message just written
  function pretend() {
    const now = Date.now();
    const held = outbox.find((m) => m.hold > now);
    if (held) pumpTimer = setTimeout(check, held.hold - now + 20);
    const m = nextToSend(outbox, now);
    if (!m || of(m.card)?.busy) return;
    const at = () => new Date().toISOString();
    outbox = outbox.filter((x) => x !== m);
    const set = (to) => (mix = null, m.card ? cards.set(m.card, { ...of(m.card), ...to, card: m.card }) : (talk = { ...talk, ...to }));
    set({ busy: true, saying: "", messages: [...of(m.card).messages, { id: m.id, sent: m.id, who: "me", text: m.text, photos: m.photos - named.length, files: named.length, names: named, at: at() }] });
    const whole = "這是示範，所以我只會說這句。\n\n裝在筆電上以後，這裡就是**你和總管的同一段對話**，在電腦上說到一半，手機接著說就好。";
    let n = 0;
    const step = () => {
      if (!of(m.card).busy) return; // stopped
      n += 3;
      set({ saying: whole.slice(0, n) });
      if (n >= whole.length) {
        set({ busy: false, saying: "", messages: [...of(m.card).messages, { id: `a${m.id}`, sent: "", who: "them", text: whole, files: 0, at: at() }] });
        readNew(of(m.card));
        pump();
        changed();
      } else setTimeout(step, 60);
      soon();
    };
    setTimeout(step, 700);
    soon();
    changed();
  }

  // --- wiring -------------------------------------------------------------------------------

  recall();
  const before = sample ? null : stored(KEYS.shots);
  if (typeof before === "string" && !outbox.some((m) => m.id === before)) {
    photos.get(before).then((all) => {
      if (!all.length || shots.length || stored(KEYS.shots) !== before) return;
      [shots, shotsId] = [all, before];
      showShots();
    });
  }
  const phone = matchMedia("(hover: none), (pointer: coarse)");
  box.addEventListener("input", typed);
  box.addEventListener("keydown", (e) => {
    // Enter also picks a word while typing Chinese; that one is not "send".
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229 || phone.matches) return;
    e.preventDefault();
    $("send").dataset.act === "send" && $("send").click();
  });
  $("send").addEventListener("pointerdown", (e) => e.preventDefault()); // the keyboard stays
  // Any tap lets the phone speak from here on. Before the button's own work, which may stop it.
  document.addEventListener("click", () => (talking || ["spoken", "all"].includes(reads)) && reader.wake(), true);
  $("quiet").addEventListener("click", (e) => e.currentTarget.textContent === "停止唸" && reader.quiet());
  $("ear-off").addEventListener("click", () => {
    endTalk();
    voice.cancel();
  });
  $("talk-on").addEventListener("click", startTalk);
  const adds = (yes) => {
    $("adds").hidden = !yes;
    $("add").setAttribute("aria-expanded", String(yes));
    if (yes) $("add-photo").focus();
    dock();
  };
  const pick = (kinds) => () => {
    adds(false);
    $("add").focus();
    $("pick").accept = kinds; // with "image/*" phones offer the camera and the photos
    $("pick").click();
  };
  $("add").addEventListener("click", () => adds($("adds").hidden));
  $("adds").addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    adds(false);
    $("add").focus();
  });
  $("add-photo").addEventListener("click", pick("image/*"));
  $("add-file").addEventListener("click", pick(""));
  $("pick").addEventListener("change", () => {
    const files = [...$("pick").files];
    $("pick").value = ""; // the same photo can be chosen again
    chosen(files);
  });
  box.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files ?? [])];
    // Copied cells come as words and as a picture of them: the words are meant. Copied
    // files may come with their names as words.
    const words = e.clipboardData?.getData("text/plain").split(/[\r\n]+/).filter(Boolean) ?? [];
    if (!files.length || words.some((w) => !files.some((f) => w.endsWith(f.name)))) return;
    e.preventDefault();
    chosen(files);
  });
  $("down").addEventListener("click", toEnd);
  $("aim-to").addEventListener("click", () => {
    const at = inView ? space : homeOf(aim());
    const some = matters().filter((t) => homeOf(t.id) === at).map((t) => ({ text: t.title, now: things.find((x) => x.id === t.id)?.now, id: t.id })).sort((a, b) => lately(b.id) - lately(a.id));
    choose({ now: aim(), space: at, name: titleOf(at), things: some, words: box.value.trim(), aim: aimAt });
  });
  $("aim-off").addEventListener("click", () => aimAt(inView ? space : homeOf(aim())));
  addEventListener("scroll", () => inView && ($("down").hidden = atEnd()), { passive: true });
  const view = window.visualViewport;
  const lift = () => {
    // Where the keyboard covers the page instead of shrinking it, the row moves above it.
    const kb = view.scale > 1.05 ? 0 : Math.max(0, innerHeight - view.height - view.offsetTop);
    const end = inView && atEnd();
    document.documentElement.style.setProperty("--kb", `${kb}px`);
    if (end) toEnd();
  };
  view?.addEventListener("resize", lift);
  addEventListener("resize", fit);
  view?.addEventListener("scroll", lift);
  document.addEventListener("visibilitychange", () => (document.visibilityState === "visible" ? (listen(), takeShared()) : leave()));
  addEventListener("pagehide", leave);
  addEventListener("online", listen);
  addEventListener("pageshow", (e) => e.persisted && listen());
  addEventListener("storage", (e) => {
    if (e.key !== null && e.key !== KEYS.outbox && e.key !== KEYS.answers) return;
    sync();
    if (live) pump(); // a hidden copy only watches
    draw();
  });
  if (!sample) setInterval(() => source && Date.now() - heard > QUIET_MS && listen(), 5000);

  return {
    answer, answered, forget, news, stop, submit,
    /** The button was tapped as something else than "send". */
    speak(act) {
      if (act === "talk") reader.quiet();
      if (talking && act === "talk") return listenOn(); // the rest of the answer is in the chat
      ({ talk: () => voice.start(), heard: voice.finish, again: voice.again })[act]?.();
    },
    busy,
    /** Goes to where something new was said. */
    toNews: () => visit(news()?.space ?? space),
    /** Turns to one matter: what is written next is about it. */
    about(card) {
      visit(homeOf(card));
      aimed = card;
      keepAim();
      dock();
      box.focus();
    },
    titleOf,
    homeOf,
    spaces: () => (carded && spaces.length ? [{ id: "", name: "日常" }, ...spaces] : []),
    /** One message as the chat shows it, for a page of older ones. */
    row: rowOf,
    given,
    decided: () => things.flatMap((t) => (t.decided ?? []).map((text) => ({ id: t.id, title: t.text, space: homeOf(t.id), text }))).map((d) => ({ d, day: lastDay(d.text) })).sort((a, b) => b.day - a.day).map((x) => x.d),
    sections: () => ["", ...spaces.map((s) => s.id)].flatMap((id) => sections(merged(inSpace(id))).map((s) => ({ ...s, space: id, name: titleOf(s.card) }))).sort((a, b) => when(b) - when(a)),
    /** What is on this phone with all these words in it, newest first. */
    here(text) {
      const words = text.toLowerCase().split(/\s+/);
      return every().flatMap((t) => t.messages.filter((m) => (m.who === "me" || m.who === "them") && words.every((w) => m.text.toLowerCase().includes(w))).map((m) => ({ ...m, card: t.card ?? "", space: homeOf(t.card ?? "") }))).sort((a, b) => when(b) - when(a)).slice(0, 25);
    },
    /** Whether a message is among those the chat has now. */
    has: ({ card, id }) => merged(inSpace(homeOf(card))).slice(-shown).some((m) => m.card === card && m.id === id),
    jump({ card, id }) {
      visit(homeOf(card));
      const el = [...$("talk").children].find((x) => x.dataset.id === `${card}${id}`);
      if (!el) return;
      el.scrollIntoView({ block: "center" });
      el.classList.add("hit");
      setTimeout(() => el.classList.remove("hit"), 4000);
    },
    speaking: () => Boolean(talking || voice.state()) || reader.reading(),
    /** From the laptop's records: is there chat, and how the chief is called. */
    state({ chat: offered, voice: hears, undo: undo_, handsfree: free, barge: cuts, pause: still, speaker, voiceName: who, read, chief: name, cards: cards_, things: list, more, spaces: projects }) {
      const was = JSON.stringify([carded, things, spaces]);
      // null: could not be read now. What the owner is writing must not move for that, nor
      // because its card was finished: the laptop still takes words about it.
      [carded, things, spaces] = [cards_, list ?? things, cards_ ? projects ?? spaces : []];
      if (list) longer = more;
      read_ ||= offered && (!cards_ || Boolean(projects));
      for (const { id, text, space: at } of things) known.set(id, { text, space: at });
      for (const { id, name: text } of spaces) known.set(id, { text, space: id });
      const closed = (id) => Boolean(id) && id.startsWith("S") && read_ && !spaces.some((s) => s.id === id);
      if (offered && (!carded || (aimed && closed(aimed)))) aimed = null;
      if (offered && closed(space)) space = ""; // or cards are off
      if (was !== JSON.stringify([carded, things, spaces])) {
        mix = null;
        if (on && inView) soon(); // names and places may differ
      }
      chief = name;
      handsfree = free;
      pause = still;
      barge = cuts;
      voiceName = who;
      reader.voiced(speaker);
      if (read === "off" && !talking) reader.quiet();
      else if (reads !== null && reads !== read) reader.wake(); // chosen just now, which is a tap
      reads = read;
      mouth = hears && Boolean(navigator.mediaDevices && window.MediaRecorder);
      box.placeholder = `跟${chief}說…`;
      undoable = undo_;
      sync();
      if (!sample) answers = openAnswers(answers, outbox, Date.now()); // old ones stop counting
      if (!offered || !mouth) {
        endTalk();
        voice.cancel(); // its buttons are gone
      }
      if (offered === on) {
        dock();
        return fit(); // the text size may have changed
      }
      on = offered;
      if (on) {
        listen();
        tidy();
        takeShared();
      } else {
        hush();
        stopReading();
      }
      typed();
    },
    show(yes) {
      inView = yes;
      if (yes) rows.clear();
      draw(yes);
      if (yes) toEnd();
    },
    write(text) {
      box.value = [box.value, text].filter(Boolean).join("\n");
      typed();
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    },
  };
}
