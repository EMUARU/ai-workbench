"""Private never flows into general (#71): the separation as an invariant.

Information can reach a general conversation only through general memory, general
chats, or the general agent's own tools. So the invariant has two halves:

- general cannot *read* private (extraPaths, sessions, file tools)  -- existing rules;
- private cannot *write* where general reads (its own file tools)   -- rule ``private-writes``.

``move`` is the only code that writes memory, and it only moves general -> private.
"""

from __future__ import annotations

from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.scopes.audit import audit
from ai_workbench.scopes.notes import move
from ai_workbench.scopes.render import render

GW, PW = r"D:\AI_Workbench\openclaw-workspace", r"D:\AI_Workbench\openclaw-private"


def errors(cfg):
    return sorted({f.rule for f in audit(cfg) if f.level == "error"})


def test_private_agent_with_unrestricted_file_tools_is_an_error():
    # The private agent could write private notes into the general workspace's
    # MEMORY.md, and the general agent would then find them.
    cfg = render(GW, PW)
    cfg["agents"]["entries"]["private"]["tools"]["fs"]["workspaceOnly"] = False
    assert "private-writes" in errors(cfg)


def test_private_file_rule_follows_defaults():
    cfg = render(GW, PW)
    del cfg["agents"]["entries"]["private"]["tools"]
    assert "private-writes" in errors(cfg)
    cfg["agents"]["defaults"]["tools"] = {"fs": {"workspaceOnly": True}}
    assert "private-writes" not in errors(cfg)


segment = st.text(alphabet="abcxyz-_0123", min_size=1, max_size=6)
paths = st.lists(segment, min_size=1, max_size=4)


@st.composite
def workspace_pair(draw):
    """Two absolute workspaces, neither inside the other, Windows or POSIX."""
    win = draw(st.booleans())
    a, b = draw(paths), draw(paths)
    k = 0
    while k < min(len(a), len(b)) and a[k].lower() == b[k].lower():
        k += 1
    if k == len(a) or k == len(b):  # one is a prefix of the other: make them diverge
        b = [*b[:k], b[k] + "-p" if k < len(b) else "p"]
        if [s.lower() for s in a[: len(b)]] == [s.lower() for s in b[: len(a)]]:
            b = [*b, "q"]
            a = [*a, "r"]
    if win:
        return "D:\\" + "\\".join(a), "D:\\" + "\\".join(b)
    return "/" + "/".join(a), "/" + "/".join(b)


@settings(max_examples=400, deadline=None)
@given(workspace_pair(), st.sampled_from([None, "ollama/qwen3:8b"]))
def test_rendered_settings_always_pass(pair, local):
    gw, pw = pair
    g, p = gw.lower().replace("\\", "/"), pw.lower().replace("\\", "/")
    if g.startswith(p + "/") or p.startswith(g + "/") or g == p:
        return
    cfg = render(gw, pw, local_model=local)
    assert errors(cfg) == []
    if local:
        assert [f for f in audit(cfg, local_only=True) if f.level == "error"] == []


@settings(max_examples=400, deadline=None)
@given(
    pair=workspace_pair(),
    where=st.sampled_from(["global", "general"]),
    shape=st.sampled_from(["root", "child", "parent", "dotdot"]),
)
def test_general_memory_path_covering_private_is_always_caught(pair, where, shape):
    gw, pw = pair
    g, p = gw.lower().replace("\\", "/"), pw.lower().replace("\\", "/")
    if g.startswith(p + "/") or p.startswith(g + "/") or g == p:
        return
    sep = "\\" if ":" in gw else "/"
    if shape == "root":
        bad = pw
    elif shape == "child":
        bad = pw + sep + "memory"
    elif shape == "parent":
        bad = pw.rsplit(sep, 1)[0]
        bad = bad + sep if bad.endswith(":") or not bad else bad
    else:
        bad = gw + sep + sep.join([".."] * gw.count(sep)) + pw[2:]
        if ":" not in gw:
            bad = gw + sep + sep.join([".."] * gw.count(sep)) + pw
    cfg = render(gw, pw)
    if where == "global":
        cfg["memory"] = {"search": {"extraPaths": [bad]}}
    else:
        cfg["agents"]["entries"]["main"]["memory"]["search"]["extraPaths"] = [bad]
    assert "extraPaths" in errors(cfg), bad


def test_move_only_goes_general_to_private(tmp_path):
    general, private = tmp_path / "g", tmp_path / "p"
    general.mkdir()
    (general / "MEMORY.md").write_text("a\n我住在台北\nb\n", encoding="utf-8")
    (private / "MEMORY.md").parent.mkdir()
    (private / "MEMORY.md").write_text("secret\n", encoding="utf-8")
    move(general / "MEMORY.md", [2], private, date(2026, 12, 19))
    assert (general / "MEMORY.md").read_text(encoding="utf-8") == "a\nb\n"
    assert (private / "MEMORY.md").read_text(encoding="utf-8") == "secret\n"
    moved = private / "memory" / "moved-from-general-2026-12-19.md"
    assert moved.read_text(encoding="utf-8") == "我住在台北\n"
    assert "secret" not in "".join(p.read_text(encoding="utf-8") for p in general.rglob("*.md"))
