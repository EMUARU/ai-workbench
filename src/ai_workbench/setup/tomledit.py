"""Change single settings in a TOML file somebody may have edited (docs/setup.md, proof 3).

Only the lines of the settings that change are touched; comments and everything else stay.
The result is parsed again and must be exactly the old settings plus the changes, otherwise
nothing is written.
"""

from __future__ import annotations

import json
import re
import tomllib
from copy import deepcopy

Values = dict[str, dict[str, object]]  # "a.b" -> {key: value}; None takes the key out


class EditError(ValueError):
    pass


def value(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return repr(v)
    if isinstance(v, str):
        # TOML basic strings take JSON's escapes; DEL is the one JSON leaves as it is
        return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(v, list):
        return "[" + ", ".join(value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {value(x)}" for k, x in v.items()) + " }"
    raise TypeError(type(v).__name__)


def _key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else value(k)


def _table(data: dict, section: str) -> dict:
    for part in section.split("."):
        data = data.setdefault(part, {})
        if not isinstance(data, dict):
            raise EditError(f"[{section}] 不是一個區塊")
    return data


def _headers(lines: list[str]) -> list[tuple[int, str]]:
    """(line, section) of every real header: not those inside a multi-line value."""
    out, start = [], 0
    for i, line in enumerate(lines):
        m = re.match(r"\s*(\[\[?)\s*([A-Za-z0-9_.-]+)\s*\]\]?\s*(#.*)?$", line)
        if not m:
            continue
        try:
            tomllib.loads("\n".join(lines[start:i]))
        except tomllib.TOMLDecodeError:
            continue
        out.append((i, m[2] if m[1] == "[" else f"{m[2]}[]"))
        start = i
    return out


def _span(lines: list[str], first: int, end: int, key: str) -> tuple[int, int] | None:
    """The lines ``key = ...`` takes in lines[first:end], which may be more than one."""
    pattern = re.compile(rf"\s*(?:{re.escape(key)}|\"{re.escape(key)}\")\s*=")
    for i in range(first, end):
        if not pattern.match(lines[i]):
            continue
        for j in range(i + 1, end + 1):
            try:
                tomllib.loads("\n".join(lines[i:j]))
            except tomllib.TOMLDecodeError:
                continue
            return i, j
    return None


def edit(text: str, changes: Values) -> str:
    if "\r\n" in text:  # saved on Windows
        plain = text.replace("\r\n", "\n")
        out = edit(plain, changes)
        return text if out == plain else out.replace("\n", "\r\n")
    text = text.removeprefix("\ufeff")  # Notepad may put this in front; TOML has none
    try:
        want = deepcopy(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise EditError(f"看不懂這個檔案：{exc}") from None
    lines = text.split("\n")
    for section, values in changes.items():
        for key, new in values.items():
            if new is None and key not in _table(deepcopy(want), section):
                continue
            table = _table(want, section)
            if key in table and table[key] == new and type(table[key]) is type(new):
                continue
            heads = _headers(lines)
            at = next((i for i, name in heads if name == section), None)
            end = min((i for i, _ in heads if at is not None and i > at), default=len(lines))
            span = None if at is None else _span(lines, at + 1, end, key)
            if new is None:
                del table[key]
                if span:
                    del lines[span[0] : span[1]]
                continue
            table[key] = new
            row = f"{_key(key)} = {value(new)}"
            if at is None:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += [*([""] if lines else []), f"[{section}]", row, ""]
                continue
            if span:
                lines[span[0] : span[1]] = [row]
            else:
                while end > at + 1 and not lines[end - 1].strip():
                    end -= 1
                lines.insert(end, row)
    out = "\n".join(lines)
    try:
        ok = tomllib.loads(out) == want
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise EditError("這個檔案的寫法改不了，沒有動它")
    return out


def changed(old: Values, new: Values) -> Values:
    """What the answers say differently than last time; the rest is the owner's."""
    out: Values = {}
    for section, values in new.items():
        before = old.get(section, {})
        diff = {k: v for k, v in values.items() if k not in before or before[k] != v}
        if diff := diff | {k: None for k in before if k not in values}:
            out[section] = diff
    return out
