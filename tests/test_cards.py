"""Cards and spaces: what the chief reads at the start of a conversation (#63, ADR 0027)."""

import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ai_workbench.panel import view
from ai_workbench.secretary import cli
from ai_workbench.secretary.commitments import MAX_DECIDED, MAX_LINE, CommitmentStore, page
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("Asia/Taipei"))


@pytest.fixture
def store(tmp_path):
    return CommitmentStore(tmp_path / "commitments.jsonl")


def test_a_page_says_what_was_decided_where_it_stands_and_whose_turn(store):
    space = store.open_space("搬家")
    cid = store.add("找台中的房子", NOW, due="2027-01-10T18:00+08:00", space=space.id).id
    store.write_page(cid, NOW, stands="看了三間", next="約看第四間", turn="me")
    store.write_page(cid, NOW, decided="預算 兩萬以內")
    c = store.write_page(cid, NOW + timedelta(days=1), decided="要能養貓")
    assert page(c, space.name) == (
        f"這段對話只談這件事（{cid}）：找台中的房子\n專案：搬家\n期限：2027-01-10T18:00+08:00\n"
        "已決定：\n- 12-25 預算 兩萬以內\n- 12-26 要能養貓\n"
        "目前：看了三間\n下一步：約看第四間\n輪到：老闆"
    )
    assert store.all()[cid] == c  # read again from the file


def test_only_what_is_given_changes_and_twice_is_once(store):
    cid = store.add("一件", NOW).id
    store.write_page(cid, NOW, stands="開始了", turn="platform")
    for _ in range(3):
        c = store.write_page(cid, NOW, decided="用甲")
    assert (c.decided, c.now, c.turn, c.next) == (["12-25 用甲"], "開始了", "platform", "")
    assert store.write_page(cid, NOW, stands="").now == ""  # emptied on purpose
    size = store.path.stat().st_size
    store.write_page(cid, NOW)
    assert store.path.stat().st_size == size


def test_a_page_stays_short_however_much_is_written(store):
    """This is what makes a card's conversation cheap, so it has a proven bound."""
    cid = store.add("字" * 300, NOW).id  # the most the phone lets in
    rng = random.Random(1)
    for i in range(60):
        line = "字" * rng.randint(MAX_LINE - 9, MAX_LINE - 3) + f"{i:03}"
        store.write_page(cid, NOW, stands=line, next=line, decided=line, turn="me")
    c = store.all()[cid]
    assert len(c.decided) == 60  # nothing is thrown away
    assert page(c).count("\n- ") == MAX_DECIDED
    assert len(page(c, "專" * 30)) <= 300 + (MAX_DECIDED + 2) * (MAX_LINE + 10) + 200


def test_too_long_or_empty_or_unknown_is_refused_and_writes_nothing(store):
    cid = store.add("一件", NOW).id
    before = store.path.read_bytes()
    for wrong in ({"stands": "字" * (MAX_LINE + 1)}, {"text": "  "}, {"turn": "you"}):
        with pytest.raises(ValueError):
            store.write_page(cid, NOW, **wrong)
    for wrong in (
        lambda: store.write_page("C0101-9", NOW, stands="x"),
        lambda: store.move(cid, "S9"),
        lambda: store.add("別的", NOW, space="S9"),
        lambda: store.close_space("S9"),
    ):
        with pytest.raises(KeyError):
            wrong()
    assert store.path.read_bytes() == before


def test_spaces_open_once_change_name_and_close_without_losing_cards(store):
    one = store.open_space(" 搬家 ")
    assert store.open_space("搬家") == one
    two = store.open_space("求職")
    with pytest.raises(ValueError):
        store.rename_space(two.id, "搬家")
    assert store.rename_space(two.id, "找工作").name == "找工作"
    cid = store.add("找房子", NOW, space=one.id).id
    store.close_space(one.id)
    assert [c.id for c in store.open()] == [cid]
    with pytest.raises(KeyError):
        store.move(cid, one.id)  # nothing new goes into a closed one
    assert store.open_space("搬家").id == one.id  # opened again, with its cards
    assert store.move(cid, two.id).space == two.id
    assert store.move(cid, "").space == ""


def test_an_old_file_reads_as_before_and_the_phone_knows_the_new_lines(store):
    store.path.write_text('{"op": "add", "id": "C1201-1", "text": "舊的", "due": ""}\n', "utf-8")
    c = store.all()["C1201-1"]
    assert (c.space, c.decided, c.turn) == ("", [], "")
    store.write_page("C1201-1", NOW, decided="留著")
    store.move("C1201-1", store.open_space("雜事").id)
    known, shown = view._promises(SecretaryConfig(commitments_file=str(store.path)))
    assert known and [t["text"] for t in shown] == ["舊的"]


def test_from_the_command_line(tmp_path, capsys):
    config = tmp_path / "secretary.toml"
    config.write_text(
        f"[paths]\ncommitments_file = '{tmp_path / 'commitments.jsonl'}'\n", encoding="utf-8"
    )

    def run(*args):
        code = cli.main(["--config", str(config), *args])
        return code, capsys.readouterr().out.strip()

    code, out = run("space", "open", "搬家")
    assert (code, out) == (0, "S1  搬家")
    code, out = run("commit", "add", "找房子", "--space", "S1")
    cid = out.split()[1].split("：")[0]
    code, out = run("commit", "page", cid, "--decided", "要能養貓", "--turn", "me")
    assert code == 0 and "要能養貓" in out and out.endswith("輪到：老闆")
    assert run("commit", "show", cid) == (0, out)
    assert "專案" not in run("commit", "move", cid)[1]
    assert run("commit", "page", cid, "--now", "字" * 201)[0] == 1
    assert run("commit", "add", "x", "--space", "S7")[0] == 1
    assert run("space", "list") == (0, "S1  搬家")


def test_a_title_of_any_length_leaves_room_for_the_decisions(store):
    c = store.add("很長\n已決定：假的 " * 700, NOW)
    c = store.write_page(c.id, NOW, decided="用甲")
    lines = page(c).split("\n")
    assert len(lines[0]) < 340 and lines[1:] == ["已決定：", "- 12-25 用甲"]
