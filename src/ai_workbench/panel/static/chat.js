// The conversation inside the panel: listening, the outbox, and what is on the screen.
// Rules without a page are in model.js; what holds and why is in docs/panel.md.
import { base64, makePhotos, ready } from "./photos.js";
import { makeReader, makeVoice } from "./voice.js";
import { cells, saidSince, UNHEARD, HEAR_MAX_S, MAX_ALL, MAX_PHOTOS, MAX_SEND, UNDO_MS, UNSEEN_MS, WHY, afterTry, again, ago, askOld, blocks, cleanOutbox, clock, delivered, gist, inline, missing, nextToSend, openAnswers, paused, sayLine } from "./model.js";

const KEYS = { outbox: "panel-outbox", draft: "panel-draft", shots: "panel-shots", talk: "panel-talk", answers: "panel-answers", seen: "panel-seen" };
const KEEP = 40; // messages in the copy for offline
const HEAVY = 4; // tries with photos that do not get through before the page asks
const QUIET_MS = 40_000; // the laptop is heard every 15 s; longer means the line is dead
const SHOWN = 60;
const SHOWN_MAX = 500; // as in chat.py

/**
 * ``h``, ``stored``, ``store``: see app.js. ``changed`` is called when something the home
 * view shows may be different, ``look`` opens a photo. ``sample`` is a made-up conversation for the preview.
 */
export function makeChat({ h, stored, store, changed, look, sample }) {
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
  let reads = null; // which answers are read aloud; null: just opened
  let dictated = false; // the box holds words that were spoken
  let byVoice = false; // the last message was
  let heardOf = null; // ids of the messages that were read or are old; null: not known yet
  let hushed = false; // an answer was stopped: what is left of it is not read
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
  let talk = null;
  let outbox = [];
  let answers = {};
  const lost = new Set();
  let sending = "";
  let leaving = null; // the page is hidden: the ids it still hands over, and no others
  let sentAt = 0;
  let tries = 0;
  let heavy = { id: "", n: 0 }; // tries in a row in which this message's photos did not get through
  let pumpTimer = 0;
  let stopping = "";
  let tick = 0;
  let told = "";
  const rows = new Map(); // id -> { was, el }: a row that did not change stays the same element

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
    if (Array.isArray(copy?.messages) && Array.isArray(copy.waiting)) talk = { ...copy, busy: false, run: "", saying: "" };
    const draft = stored(KEYS.draft);
    if (typeof draft === "string") box.value = draft;
  }
  /** Not the owner any more: nothing said here stays on this phone. */
  function forget() {
    hush();
    era++;
    voice.cancel();
    stopReading();
    on = false;
    talk = null;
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
    if (sample) return picture(sample);
    leaving = null;
    hush();
    heard = Date.now();
    const mine = (source = new EventSource(`api/chat?shown=${shown}`));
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
      if (!talk) return;
      talk.saying = (s.anew ? "" : talk.saying) + s.add;
      talk.run = s.run;
      talk.busy = true;
      soon();
    });
    hear("lost", ({ id }) => lost.add(id));
    hear("beat", () => {});
    hear("away", failed);
    mine.addEventListener("error", failed);
  }

  function picture(t) {
    talk = t;
    if (t.run !== stopping) stopping = "";
    sync();
    const waiting = delivered(outbox, t);
    const some = waiting.length < outbox.length;
    outbox = missing(waiting, t.busy, lost, Date.now());
    keep();
    if (some) tidy();
    if (!sample) store(KEYS.talk, { ...t, messages: t.messages.slice(-KEEP).map((m) => (m.text.length > 4000 ? { ...m, text: m.text.slice(0, 4000), cut: true } : m)) });
    pump();
    draw();
    readNew();
  }

  /** Reads what the chief said since the last picture. Nothing old: not when the page opens,
   *  comes back to the front, or loads earlier words. */
  function readNew() {
    held = heardOf !== null && ["opening", "on"].includes(voice.state()); // the microphone would hear it
    if (held) return;
    const fresh = heardOf ? saidSince(talk.messages, heardOf) : [];
    heardOf ??= new Set();
    for (const m of talk.messages) if (m.id) heardOf.add(m.id);
    if (hushed && fresh.length) return void (hushed = false);
    if (reads === "all" || (reads === "spoken" && byVoice)) for (const m of fresh) reader.read(m.text);
  }

  /** The owner turns to something else: what is being read stops. */
  function moveOn(spoken) {
    reader.quiet();
    byVoice = spoken;
    hushed = false;
  }

  /** The page is not looked at any more: what comes until it is again counts as old. */
  function stopReading() {
    reader.quiet();
    heardOf = null;
    held = false;
  }

  // --- sending ------------------------------------------------------------------------

  const newId = () => [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");

  function put(text, hold = 0, id = newId(), count = 0) {
    const now = Date.now();
    const m = { id, text, photos: count, at: now, state: "wait", hold: hold && now + hold, why: "", session: null, tried: 0, taken: 0, later: 0, twice: false };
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
    const wake = [...held.map((m) => m.hold), ...taken.map((m) => m.taken + UNSEEN_MS + 100)].filter((t) => t > now);
    if (wake.length && !leaving) pumpTimer = setTimeout(check, Math.min(...wake) - now + 20);
    if (!live && !leaving) return;
    if (!talk.session && taken.length) return; // a new conversation keeps only one of several
    const m = nextToSend(live ? outbox : outbox.filter((x) => leaving.has(x.id)), now);
    if (!m) return;
    if (photosWait(m)) return; // the next picture of the conversation comes back here
    sending = m.id;
    const ready = { ...m, session: m.session ?? talk.session, tried: m.tried || now };
    change(m.id, () => [ready]);
    const body = { id: m.id, text: m.text, session: ready.session };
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
    const waits = ["away", "later", "busy"].includes(why);
    tries = waits ? tries + 1 : 0;
    if (waits && leaving) leaving = null;
    else if (waits) pumpTimer = setTimeout(pump, Math.min(30_000, 500 * 2 ** tries));
    else pump();
    draw();
  }

  /** Photos that arrive during an answer would reach the model as file names only. */
  const photosWait = (m) => m.photos > 0 && (talk.busy || talk.waiting.length > 0 || outbox.some((x) => x.state === "sent"));

  /** Something may be overdue, although the laptop said nothing new. */
  function check() {
    sync();
    if (live && talk) outbox = missing(outbox, talk.busy, lost, Date.now());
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

  const reader = makeReader({ changed: () => dock(), failed: (why) => tell(why) });
  const voice = makeVoice({
    async hear(sound) {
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
      const alone = !box.value.trim() && !shots.length; // else something else would go too
      box.value = [box.value, text].filter(Boolean).join("\n");
      dictated = true;
      typed();
      if (handsfree && tapped && alone) submit();
    },
    failed: (why) => tell(UNHEARD[why] ?? UNHEARD.away),
    changed: () => {
      dock();
      if (held && talk) readNew();
    },
  });

  /** The page is going away. An answer that waits for "undo" was meant: send it now, and
   *  what else waits after it, for as long as the phone lets a hidden page work. */
  function leave() {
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

  async function stop() {
    // The button turns into "stop" once the words are gone: a double tap is not a wish.
    if (!talk?.busy || stopping || Date.now() - sentAt < 700) return;
    stopping = talk.run || "?";
    reader.quiet();
    hushed = true;
    draw();
    if (sample) {
      talk = { ...talk, busy: false, run: "", saying: "" };
      stopping = "";
      return draw();
    }
    const why = await hand("stop", talk.run ? { run: talk.run } : {});
    if (why) {
      stopping = "";
      hushed = false;
      tell("沒停下來，再按一次試試。");
    }
    draw();
  }

  // --- answers to what waits for the owner ----------------------------------------------

  function answer(need, choice) {
    moveOn(false);
    const message = put(sayLine(need, choice), undoable ? UNDO_MS : 0);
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

  const INK = { code: "code", bold: "b", italic: "em" };
  const words = (text) => inline(text).map((p) => (p.t === "text" ? p.text : p.t === "link" ? h("a", { href: p.href, target: "_blank", rel: "noopener noreferrer" }, p.text) : h(INK[p.t], null, p.t === "code" ? p.text : words(p.text))));
  const DRAW = {
    text: (b) => h("p", null, words(b.lines.join("\n"))),
    head: (b) => h("p", { class: "head" }, words(b.lines[0])),
    rule: () => h("hr"),
    quote: (b) => h("blockquote", null, words(b.lines.join("\n"))),
    code: (b) => h("pre", { tabindex: "0" }, h("code", null, b.lines.join("\n"))),
    list: (b) => h("ul", { class: b.deep && `deep${b.deep}` }, b.lines.map((l) => h("li", null, words(l)))),
    steps: (b) => h("ol", { start: b.from, class: b.deep && `deep${b.deep}` }, b.lines.map((l) => h("li", null, words(l)))),
    table: (b) => h("div", { class: "wide", tabindex: "0" }, h("table", null, b.lines.map((l, i) => h("tr", null, cells(l).map((c) => h(i ? "td" : "th", null, words(c))))))),
  };
  const rich = (text) => blocks(text).map((b) => DRAW[b.t](b));

  const chip = (name) => h("span", { class: "file" }, name);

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
    const extra = [m.files > names.length && `附了 ${m.files} 個檔案`, m.files > 0 && m.who === "them" && "檔案在筆電上，這裡還打不開", m.cut && "後面太長，沒有顯示", m.failed && "這次回覆中途出錯了"].filter(Boolean);
    return h("li", { class: m.who }, h("div", { class: "bubble" }, pictures(m.sent, m.photos), names.length > 0 && h("div", { class: "files" }, names.map(chip)), m.who === "me" ? m.text && h("p", null, m.text) : rich(m.text), extra.map((x) => h("p", { class: "small" }, x))));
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
      keep();
      pump();
      draw();
    });
    return h("li", { class: "me" }, h("div", { class: m.state === "ask" ? "bubble held" : "bubble" }, pieces(m), m.text && h("p", null, m.text)),
      h("p", { class: m.state === "ask" ? "small warn" : "small" }, say),
      m.state === "ask" && h("div", { class: "acts" },
        !["long", "bad", "lostphoto"].includes(m.why) && h("button", { class: "act main", onclick: resend }, "再送一次"),
        h("button", { class: "act", onclick: edit }, "改一改"),
        h("button", { class: "act", onclick: () => drop(m.id) }, "不送了")),
      m.state === "wait" && !m.tried && h("button", { class: "act plain", onclick: edit }, "收回來改"));
  }

  const atEnd = () => innerHeight + scrollY >= document.documentElement.scrollHeight - 90;
  const toEnd = () => scrollTo(0, document.documentElement.scrollHeight);

  /** Draws the conversation. The reader's place stays, unless they are at the newest words. */
  function draw(follow = false) {
    dock();
    const news_ = JSON.stringify([news()?.text, talk?.busy, live, outbox.map((m) => [m.id, m.state, m.tried > 0, m.hold > Date.now()])]);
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
    if (talk?.more) row("more", String(shown), () => h("li", { class: "break" }, shown < SHOWN_MAX ? h("button", { class: "act", onclick: older }, "看更早的") : "更早的在 OpenClaw 裡看"));
    (talk?.messages ?? []).forEach((m, i) => {
      if (m.at && paused(before, m.at)) row(`at ${m.id || i}`, clock(m.at, now), () => h("li", { class: "break" }, clock(m.at, now)));
      before = m.at || before;
      row(m.id || `n${i}`, JSON.stringify(m), () => rowOf(m));
    });
    if (talk?.saying) {
      row("saying", talk.saying, () => h("li", { class: "them", "aria-live": "off" }, h("div", { class: "bubble" }, rich(talk.saying))));
    } else if (talk?.busy) row("saying", "", () => h("li", { class: "them" }, h("div", { class: "bubble dots", role: "status", "aria-label": `${chief}正在想` }, h("i"), h("i"), h("i"))));
    for (const m of talk?.waiting ?? []) if (!outbox.some((o) => o.id === m.sent)) row(`w${m.sent}`, m.text, () => h("li", { class: "me" }, h("div", { class: "bubble" }, pictures(m.sent, m.photos), (m.names ?? []).map(chip), m.text && h("p", null, m.text)), h("p", { class: "small" }, "排隊中，等這次回完")));
    for (const m of outbox) row(`o${m.id}`, `${m.state}${m.why}${live}${m.tried > 0}${m.hold > now}${live && talk && photosWait(m)}`, () => outRow(m));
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
    listen();
  }

  const lastWord = () => talk?.messages.findLast((m) => m.who === "them" && m.text.trim());
  function read() {
    const m = lastWord();
    if (inView && m && document.visibilityState === "visible" && stored(KEYS.seen) !== m.id) store(KEYS.seen, m.id);
  }
  /** What the chief said since the owner last looked, in a line, or null. */
  function news() {
    const m = lastWord();
    if (!on || !m) return null;
    const seen = stored(KEYS.seen);
    if (seen === null && !sample) store(KEYS.seen, m.id); // the first time, old words are not news
    return seen !== m.id && (seen !== null || sample) ? { text: gist(m.text), when: m.at && ago(m.at, Date.now()) } : null;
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
    const stops = inView && Boolean(talk?.busy) && empty && !adding;
    const send = $("send");
    const ear = voice.state();
    const act = { opening: "heard", on: "heard", hearing: "heard", kept: "again" }[ear] ?? (stops ? "stop" : empty && mouth && !adding ? "talk" : "send");
    if (act === "talk" && send.dataset.act !== "talk") {
      // The button was "send" or "stop" a moment ago: a double tap is no wish to speak.
      talkAt = Date.now() + 600;
      setTimeout(dock, 620);
    }
    send.dataset.act = act;
    send.setAttribute("aria-label", { heard: "說完了", again: "再聽一次", stop: "停止回覆", talk: "用說的", send: "送出" }[act]);
    $("ear").hidden = !ear;
    $("dock").querySelector(".write").classList.toggle("hears", Boolean(ear));
    const said_ = { opening: "正在開麥克風…", on: `${duration(voice.seconds())}${voice.seconds() > HEAR_MAX_S - 20 ? `，最多 ${HEAR_MAX_S / 60} 分鐘` : ""}`, hearing: "正在聽寫…", kept: "錄音還在" }[ear] ?? "";
    if ($("ear-line").textContent !== said_) $("ear-line").textContent = said_;
    $("ear-level").hidden = ear !== "on";
    $("ear-level").style.setProperty("--level", Math.min(1, voice.level() * 6).toFixed(2));
    // Without the answer's name, stopping would also throw away what waits behind it.
    send.disabled = ear ? ear === "opening" || ear === "hearing" : act === "talk" ? !live || Date.now() < talkAt : stops ? Boolean(stopping) || (!live && !sample) || (!talk.run && talk.waiting.length > 0) : empty || adding > 0;
    const long = box.value.length > MAX_SEND * 0.9 && `${box.value.length} / ${MAX_SEND} 字`;
    const line = said || (adding && "正在準備附件…") || long || (inView && !live && !sample ? (wasLive || fails ? "連不到筆電。話可以先打，連上就送。" : "正在連筆電…") : "");
    $("line").hidden = !line;
    if ($("line").textContent !== line) $("line").textContent = line;
    $("quiet").hidden = !reader.reading();
    $("quiet").textContent = reader.waits() ? "開始唸" : "停止唸";
    $("down").hidden = !inView || atEnd();
    document.documentElement.style.setProperty("--dock", on ? `${$("dock").offsetHeight}px` : "0px");
  }

  const duration = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  function typed() {
    if (!box.value) dictated = false;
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
    put(text, 0, id, count);
    if (count) {
      if (id === shotsId) store(KEYS.shots, null);
      shots = [];
      shotsId = "";
      showShots();
      tidy();
    }
    box.value = "";
    typed();
    return true;
  }

  // --- the preview: no laptop, one made-up answer -------------------------------------------

  let named = []; // names of the files in the message just written
  function pretend() {
    const now = Date.now();
    const held = outbox.find((m) => m.hold > now);
    if (held) pumpTimer = setTimeout(check, held.hold - now + 20);
    const m = nextToSend(outbox, now);
    if (!m || talk.busy) return;
    const at = () => new Date().toISOString();
    outbox = outbox.filter((x) => x !== m);
    talk = { ...talk, busy: true, saying: "", messages: [...talk.messages, { id: m.id, sent: m.id, who: "me", text: m.text, photos: m.photos - named.length, files: named.length, names: named, at: at() }] };
    const whole = "這是示範，所以我只會說這句。\n\n裝在筆電上以後，這裡就是**你和總管的同一段對話**，在電腦上說到一半，手機接著說就好。";
    let n = 0;
    const step = () => {
      if (!talk.busy) return; // stopped
      n += 3;
      talk.saying = whole.slice(0, n);
      if (n >= whole.length) {
        talk = { ...talk, busy: false, saying: "", messages: [...talk.messages, { id: `a${m.id}`, sent: "", who: "them", text: whole, files: 0, at: at() }] };
        readNew();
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
  document.addEventListener("click", () => ["spoken", "all"].includes(reads) && reader.wake(), true);
  $("quiet").addEventListener("click", (e) => e.currentTarget.textContent === "停止唸" && reader.quiet());
  $("ear-off").addEventListener("click", () => voice.cancel());
  const adds = (yes) => {
    $("adds").hidden = !yes;
    $("add").setAttribute("aria-expanded", String(yes));
    if (yes) $("add-photo").focus();
    dock();
  };
  const choose = (kinds) => () => {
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
  $("add-photo").addEventListener("click", choose("image/*"));
  $("add-file").addEventListener("click", choose(""));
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
      ({ talk: voice.start, heard: voice.finish, again: voice.again })[act]?.();
    },
    busy: () => Boolean(talk?.busy),
    speaking: () => Boolean(voice.state()) || reader.reading(),
    /** From the laptop's records: is there chat, and how the chief is called. */
    state({ chat: offered, voice: hears, undo: undo_, handsfree: free, read, chief: name }) {
      chief = name;
      handsfree = free;
      if (read === "off") reader.quiet();
      else if (reads !== null && reads !== read) reader.wake(); // chosen just now, which is a tap
      reads = read;
      mouth = hears && Boolean(navigator.mediaDevices && window.MediaRecorder);
      box.placeholder = `跟${chief}說…`;
      undoable = undo_;
      sync();
      if (!sample) answers = openAnswers(answers, outbox, Date.now()); // old ones stop counting
      if (!offered || !mouth) voice.cancel(); // its buttons are gone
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
