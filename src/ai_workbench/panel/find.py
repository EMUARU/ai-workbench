"""Finding what was said before (docs/panel.md). OpenClaw's own full-text index does the
work; no model is called and nothing is kept here.

The owner writes as they would say it: 「上個月說的民宿」. Words for a time become a filter,
words that only ask are left out. What has all the words comes first; when nothing has, the
closest: Chinese is not written with spaces, so there pairs of signs count as words.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from ai_workbench.panel import chat
from ai_workbench.panel.gateway import Refused
from ai_workbench.secretary import cards
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

MOST = 25  # hits the Gateway gives for one question
CONVERSATIONS = 199  # it takes 200 at a time; the ones talked about last
PIECES = 8  # questions at most when nothing has all the words
THINGS = 5
AROUND = 20
MAX_WORDS = 200
_ASKING = re.compile(
    r"上次|之前|以前|那個|那件|那間|這個|這件|說過的?|說的|聊過的?|聊的|講過的?|講的|談過的?|討論過?的?"
    r"|提過的?|找一下|幫我找|幫我|找找|找出|是什麼|什麼時候|什麼|怎麼|哪一?[個間件次]?|多少|有沒有"
    r"|我們|關於|[的了嗎呢吧我你在是]|[?？!！。，、,.;；:：「」\"'()（）]"
)
_MONTH = re.compile(r"(?<!\d)(1[0-2]|0?[1-9])\s*月(?!\d)")
_PAGE = re.compile(r"history-page:[A-Za-z0-9_-]{1,2000}")
_MESSAGE = re.compile(r"[A-Za-z0-9_:.-]{1,200}")
_JOB = re.compile(r"\s*\[cron:")  # what a scheduled job was told, not something anybody said


def _month(year: int, month: int) -> tuple[date, date]:
    """Its first day and the first of the next. Month 0 is the last of the year before."""
    year, month = (year, month) if month else (year - 1, 12)
    return date(year, month, 1), date(year + month // 12, month % 12 + 1, 1)


def when(text: str, today: date) -> tuple[str, str, tuple[date, date] | None]:
    """The text without its first word for a time, that word, and the days it means."""
    day, monday = timedelta(days=1), today - timedelta(days=today.weekday())
    spans = {
        "今天": (today, today + day),
        "昨天": (today - day, today),
        "前天": (today - 2 * day, today - day),
        "這週": (monday, monday + 7 * day),
        "這禮拜": (monday, monday + 7 * day),
        "上週": (monday - 7 * day, monday),
        "上禮拜": (monday - 7 * day, monday),
        "這個月": _month(today.year, today.month),
        "上個月": _month(today.year, today.month - 1),
    }
    for word, span in spans.items():
        if word in text:
            return text.replace(word, " ", 1), word, span
    if m := _MONTH.search(text):
        month = int(m[1])
        span = _month(today.year - (month > today.month), month)
        return text[: m.start()] + " " + text[m.end() :], f"{span[0].year} 年 {month} 月", span
    return text, "", None


def pieces(words: list[str]) -> list[str]:
    """What to look for one by one: pairs of Chinese signs, and other words whole."""
    out = []
    for word in words:
        for run in re.findall(r"[\u3400-\u9fff]+|[^\u3400-\u9fff]+", word):
            pairs = "\u3400" <= run[0] <= "\u9fff" and len(run) > 2
            out += [run[i : i + 2] for i in range(len(run) - 1)] if pairs else [run]
    return [p for p in dict.fromkeys(out) if len(p) > 1][:PIECES]


def _known(cfg: SecretaryConfig) -> dict[str, dict]:
    """Every conversation of the chat: the owner's, and those about something."""
    known = {cfg.panel_chat_session: {"card": "", "title": "", "space": ""}}
    if not cfg.panel_cards:
        return known
    for key, row in sorted(
        cards.rows(cfg).items(), key=lambda kv: str(kv[1]["talked"]), reverse=True
    )[:CONVERSATIONS]:
        space = str(row.get("space_id") or "")
        known[key] = {"card": row["card"], "title": str(row.get("title") or ""), "space": space}
    return known


def _things(cfg: SecretaryConfig, words: list[str], space: str | None) -> list[dict]:
    """What is on the owner's list, finished or not, with these words in its page."""
    if not cfg.panel_cards or not words:
        return []
    out = []
    items, spaces = CommitmentStore(cfg.commitments_file).read()
    for c in items.values():
        home = c.space if c.space in spaces else ""
        lines = [c.text, *reversed(c.decided), c.now, c.next]
        whole = "\n".join(lines).casefold()
        if space not in (None, home) or not all(w.casefold() in whole for w in words):
            continue
        line = next((x for x in lines[1:] if any(w.casefold() in x.casefold() for w in words)), "")
        out.append({"id": c.id, "title": c.text, "space": home, "line": line})
    return out[::-1][:THINGS]


def find(cfg: SecretaryConfig, body: object) -> dict:
    """``found``: what was said, best first; ``things``: cards about it. ``near``: nothing had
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
        known, things = _known(cfg), _things(cfg, words, space)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise chat.ChatError("broken") from None
    keys = [k for k, v in known.items() if space in (None, v["space"], v["card"] or None)]
    if space:
        keys = [k for k in keys if k != cfg.panel_chat_session]
    full = False

    def ask(query: str) -> list[dict]:
        nonlocal full
        if not keys:
            return []
        asked = {"query": query, "sessionKeys": keys, "limit": MOST}
        got = gw.call("sessions.search", asked).get("results")
        got = [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []
        full |= len(got) >= MOST
        return [hit for r in got if (hit := _hit(r, known, zone, span))]

    with chat._gateway(cfg, wait_s=30.0) as gw:
        try:
            found, near = ask(" ".join(words)), False
            if not found and len(few := pieces(words)) > 1:
                count: dict[tuple, int] = {}
                seen: dict[tuple, dict] = {}
                for piece in few:
                    for hit in ask(piece):
                        at = (hit["card"], hit["id"])
                        seen[at], count[at] = hit, count.get(at, 0) + 1
                least = max(1, max(count.values(), default=0) - 1)
                best = [at for at in seen if count[at] >= least]
                best.sort(key=lambda at: (count[at], seen[at]["at"]), reverse=True)
                found, near = [seen[at] for at in best[:MOST]], bool(best)
        except Refused:
            raise chat.ChatError("refused") from None
    return {"found": found, "things": things, "near": near, "when": word, "full": full}


def _hit(r: dict, known: dict, zone: ZoneInfo, span: tuple[date, date] | None) -> dict | None:
    of, at, text = known.get(r.get("sessionKey")), r.get("timestamp"), r.get("snippet")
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
        if not isinstance(session, str) or not chat._SESSION.fullmatch(session):
            raise chat.ChatError("bad")
        where = {"messageId": mid, "sessionId": session}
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
