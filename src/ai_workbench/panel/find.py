"""Finding what was said before (docs/panel.md). OpenClaw's own full-text index does the
work; no model is called and nothing is kept here.

The owner writes as they would say it: 「上個月說的民宿」. Words for a time become a filter,
words that only ask are left out. What has all the words comes first; when nothing has, the
closest: Chinese is not written with spaces, so there pairs of signs count as words.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from ai_workbench.panel import chat
from ai_workbench.panel.gateway import Refused
from ai_workbench.secretary import cards
from ai_workbench.secretary.commitments import Commitment, CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

MOST = 25  # hits the Gateway gives for one question
CONVERSATIONS = 199  # it takes 200 at a time; the ones talked about last
PIECES = 8  # questions at most when nothing has all the words
THINGS = 5
AROUND = 20
LONG_S = 20.0  # for all questions of one search; the page waits 45 s
EXCERPT = 120  # characters: a text this long may be cut
MAX_WORDS = 200
_ASKING = re.compile(
    r"上次|之前|以前|那個|那件|那間|這個|這件|說過的?|說的|聊過的?|聊的|講過的?|講的|談過的?|討論過?的?"
    r"|提過的?|找一下|幫我找|幫我|找找|找出|是什麼|什麼時候|什麼|怎麼|哪一?[個間件次]?|多少|有沒有"
    r"|我們|關於|[的了嗎呢吧我你在是]|[?？!！。，、,.;；:：「」\"'()（）]"
)
_WHEN = re.compile(
    r"(?P<year>去年|今年|(?<!\d)20\d\d\s*年)?\s*(?<!\d)(?P<month>\d{1,2})\s*月份?"
    r"(?:\s*(?P<date>\d{1,2})\s*[日號])?"
    r"|(?P<only>去年|今年|(?<!\d)20\d\d\s*年)"
    r"|(?P<week>上上|上|這|本)個?(?:週|周|星期|禮拜)(?P<day>[一二三四五六日天末])?"
    r"|(?P<months>上上個|上個|這個|本)月"
    r"|(?P<ago>大前天|(?<![目以之])前天(?!氣)|昨天|昨晚|今天|今晚)"
)
_AGO = {"大前天": 3, "前天": 2, "昨天": 1, "昨晚": 1, "今天": 0, "今晚": 0}
_BACK = {"上上": 2, "上": 1, "這": 0, "本": 0, "上上個": 2, "上個": 1, "這個": 0}
_HAN = "\u3400-\u9fff"
_PAGE = re.compile(r"history-page:[A-Za-z0-9_-]{1,2000}")
_MESSAGE = re.compile(r"[A-Za-z0-9_:.-]{1,200}")
_JOB = re.compile(r"\s*\[cron:")  # what a scheduled job was told, not something anybody said


def _month(year: int, month: int) -> tuple[date, date]:
    """Its first day and the first of the next. Month 0 is the last of the year before."""
    year, month = (year, month) if month > 0 else (year - 1, month + 12)
    return date(year, month, 1), date(year + month // 12, month % 12 + 1, 1)


def _span(m: re.Match, today: date) -> tuple[date, date]:
    """The days a word for a time means, from the first to the one after the last."""
    day = timedelta(days=1)
    if (named := m["year"] or m["only"]) in ("去年", "今年"):
        year = today.year - (named == "去年")
    else:
        year = int(named[:4]) if named else 0
    if m["only"]:
        return date(year, 1, 1), date(year + 1, 1, 1)
    if m["month"]:
        month = int(m["month"])
        first = date(year or today.year, month, int(m["date"] or 1))
        if not year and first > today:  # nobody looks for what was not said yet
            first = first.replace(year=today.year - 1)
        return (first, first + day) if m["date"] else _month(first.year, month)
    if m["week"]:
        monday = today - timedelta(days=today.weekday() + 7 * _BACK[m["week"]])
        if not (at := m["day"]):
            return monday, monday + 7 * day
        first = monday + timedelta(days=5 if at == "末" else "一二三四五六日天".index(at) % 7)
        first += day * (at == "天") * 6
        return first, first + day * (2 if at == "末" else 1)
    if m["months"]:
        return _month(today.year, today.month - _BACK[m["months"]])
    first = today - timedelta(days=_AGO[m["ago"]])
    return first, first + day


def when(text: str, today: date) -> tuple[str, str, tuple[date, date] | None]:
    """The text without its first word for a time, that word, and the days it means."""
    if m := _WHEN.search(text):
        try:
            return f"{text[: m.start()]} {text[m.end() :]}", m[0].strip(), _span(m, today)
        except ValueError:
            pass  # 13 月, 2 月 30 日: only words
    return text, "", None


def pieces(words: list[str]) -> list[str]:
    """What to look for one by one: pairs of Chinese signs, and other words whole."""
    out = []
    for word in words:
        for run in re.findall(f"[{_HAN}]+|[^{_HAN}]+", word):
            pairs = "\u3400" <= run[0] <= "\u9fff" and len(run) > 2
            out += [run[i : i + 2] for i in range(len(run) - 1)] if pairs else [run]
    return [p for p in dict.fromkeys(out) if len(p) > 1][:PIECES]


def _apart(words: list[str]) -> str:
    """The question for OpenClaw. It takes signs without a space between them for one word
    and looks inside of words only when no message has that word standing alone, so one
    「民宿：」 would hide every sentence with 民宿 in it. Sign by sign it looks everywhere."""
    return " ".join(re.sub(f"([{_HAN}])", r" \1 ", w) for w in words).strip()


def _known(cfg: SecretaryConfig, spaces: set[str]) -> dict[str, dict]:
    """Every conversation of the chat: the owner's, and those about something. What belongs
    to a project that is closed is in everyday, as on the page."""
    known = {cfg.panel_chat_session: {"card": "", "title": "", "space": ""}}
    if not cfg.panel_cards:
        return known
    for key, row in sorted(
        cards.rows(cfg).items(), key=lambda kv: str(kv[1]["talked"]), reverse=True
    )[:CONVERSATIONS]:
        space = row.get("space_id") if row.get("space_id") in spaces else ""
        known[key] = {"card": row["card"], "title": str(row.get("title") or ""), "space": space}
    return known


def _things(items: list[Commitment], spaces: set[str], words: list[str], space: str | None) -> list:
    """What is on the owner's list, finished or not, with these words in its page."""
    out = []
    for c in items:
        home = c.space if c.space in spaces else ""
        lines = [c.text, *reversed(c.decided), c.now, c.next]
        whole = "\n".join(lines).casefold()
        if space not in (None, home) or not all(w.casefold() in whole for w in words):
            continue
        line = next((x for x in lines[1:] if any(w.casefold() in x.casefold() for w in words)), "")
        out.append({"id": c.id, "title": c.text, "space": home, "line": line})
    return out[::-1][:THINGS]


def find(cfg: SecretaryConfig, body: object) -> dict:
    """``found``: what was said, the newest first; ``things``: cards about it. ``near``: nothing had
    all the words. ``when``: the time it was limited to. ``full``: there may be more."""
    text = body.get("text") if isinstance(body, dict) else None
    space = body.get("space") if isinstance(body, dict) else None
    if not isinstance(text, str) or not 0 < len(text.strip()) <= MAX_WORDS:
        raise chat.ChatError("bad")
    if any("\ud800" <= c <= "\udfff" for c in text):
        raise chat.ChatError("bad")
    if space is not None and (not isinstance(space, str) or (space and space[0] != "S")):
        raise chat.ChatError("bad")
    zone = ZoneInfo(cfg.timezone)
    rest, word, span = when(text, datetime.now(zone).date())
    words = _ASKING.sub(" ", rest).split() or rest.split()
    if not words:
        raise chat.ChatError("words")  # only a time: OpenClaw cannot look for that
    try:
        items, all_spaces = {}, {}
        if cfg.panel_cards:
            items, all_spaces = CommitmentStore(cfg.commitments_file).read()
        spaces = {s.id for s in all_spaces.values() if s.status == "open"}
        known, things = _known(cfg, spaces), _things([*items.values()], spaces, words, space)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise chat.ChatError("broken") from None
    keys = [k for k, v in known.items() if space in (None, v["space"])]
    full, end = False, time.monotonic() + LONG_S

    def ask(*asked: str) -> dict[tuple, dict]:
        nonlocal full
        out = {}
        if not keys or time.monotonic() > end:
            return out
        query = {"query": _apart([*asked]), "sessionKeys": keys, "limit": MOST}
        got = gw.call("sessions.search", query).get("results")
        got = [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []
        full |= len(got) >= MOST
        for r in got:
            if (hit := _hit(r, known, zone, span)) and _has(hit["text"], asked):
                out[hit["card"], hit["id"]] = hit
        return out

    with chat._gateway(cfg, wait_s=LONG_S) as gw:
        try:
            seen, near = ask(*words), False
            found = sorted(seen.values(), key=lambda x: x["at"], reverse=True)
            if not found and (few := pieces(words)) != words:
                count: dict[tuple, int] = {}
                for piece in few:
                    for at, hit in ask(piece).items():
                        seen[at], count[at] = hit, count.get(at, 0) + 1
                least = max(1, max(count.values(), default=0) - 1)
                best = [at for at in seen if count[at] >= least]
                best.sort(key=lambda at: (count[at], seen[at]["at"]), reverse=True)
                found, near = [seen[at] for at in best[:MOST]], bool(best)
        except Refused:
            raise chat.ChatError("refused") from None
    return {"found": found, "things": things, "near": near, "when": word, "full": full}


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Whether Chinese words are there as a whole: they were asked for sign by sign. Of a long
    message only a part comes along; then OpenClaw is believed."""
    if len(text) >= EXCERPT or "…" in text or "..." in text:
        return True
    return all(run in text for w in words for run in re.findall(f"[{_HAN}]+", w))


def _hit(r: dict, known: dict, zone: ZoneInfo, span: tuple[date, date] | None) -> dict | None:
    key, at, text = r.get("sessionKey"), r.get("timestamp"), r.get("snippet")
    of = known.get(key) if isinstance(key, str) else None
    ids = r.get("messageId"), r.get("sessionId")
    if of is None or not all(isinstance(x, str) for x in (*ids, text)) or _JOB.match(text):
        return None
    if not isinstance(at, int | float) or not 0 < at < 4e12:
        return None
    said = datetime.fromtimestamp(at / 1000, UTC)
    if span and not span[0] <= said.astimezone(zone).date() < span[1]:
        return None
    who = "me" if r.get("role") == "user" else "them"
    about = {"id": ids[0], "session": ids[1], "who": who, "text": text[:400]}
    return of | about | {"at": said.isoformat()}


def around(cfg: SecretaryConfig, body: object) -> dict:
    """The talk around one message, or the next page of it in one direction (``page``)."""
    if not isinstance(body, dict):
        raise chat.ChatError("bad")
    key = chat._about(cfg, body)
    page, mid, session = (body.get(k) for k in ("page", "id", "session"))
    if page is not None:
        if not isinstance(page, str) or not _PAGE.fullmatch(page):
            raise chat.ChatError("bad")
        where = {"cursor": page}
    else:
        if not isinstance(mid, str) or not _MESSAGE.fullmatch(mid):
            raise chat.ChatError("bad")
        if not isinstance(session, str) or (session and not chat._SESSION.fullmatch(session)):
            raise chat.ChatError("bad")
        # None: it stands in the conversation as it is now, also when that began again since.
        where = {"messageId": mid} | ({"sessionId": session} if session else {})
    with chat._gateway(cfg) as gw:
        try:
            got = gw.call("chat.history", {"sessionKey": key, "limit": AROUND} | where)
        except Refused:
            raise chat.ChatError("refused") from None
    pages = {
        name: c if isinstance(c := got.get(f"{name}Cursor"), str) and _PAGE.fullmatch(c) else ""
        for name in ("older", "newer")
    }
    if got.get("windowReset") is True:
        raise chat.ChatError("refused")
    return {"messages": chat.talk({"messages": got.get("messages")})["messages"]} | pages
