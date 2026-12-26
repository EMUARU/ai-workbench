"""The files of the chat: listed by matter, and the chief's can be opened (#63)."""

import http.client
import json
import threading
from urllib.parse import unquote

import pytest
from fake_gateway import FakeGateway

from ai_workbench.panel import chat, files, server
from ai_workbench.secretary.config import SecretaryConfig

MAIN = "agent:main:main"
FID = "artifact_managed_media_" + "0f" * 4 + "-0000-4000-8000-" + "0f" * 6
PLACE = "/api/chat/media/outgoing/agent%3Amain%3Amain/x/full?mediaTicket=a%2Fb"


def attached(name="報告.docx", fid=FID, kind="application/pdf", size=3004):
    a = {"artifactId": fid, "label": name, "mimeType": kind, "sizeBytes": size}
    return {"type": "attachment", "attachment": a}


def message(role, mid, at, content=(), media=()):
    meta = {"id": mid, "seq": at, "media": [*media]}
    return {"role": role, "timestamp": at, "content": [*content], "__openclaw": meta}


@pytest.fixture
def gw():
    fake = FakeGateway()
    yield fake
    fake.close()


@pytest.fixture
def cfg(gw, tmp_path):
    path = tmp_path / "openclaw.json"
    path.write_text(json.dumps({"gateway": {"port": gw.port, "auth": {"token": "t"}}}), "utf-8")
    return SecretaryConfig(
        openclaw_config=str(path), panel_chat=True, panel_owner_login="me@example.com",
        commitments_file=str(tmp_path / "commitments.jsonl"),
    )  # fmt: skip


@pytest.fixture
def get(cfg):
    site = server.make(cfg, 0)
    threading.Thread(target=site.serve_forever, daemon=True).start()

    def ask(path, **headers):
        con = http.client.HTTPConnection("127.0.0.1", site.server_address[1], timeout=20)
        con.request("GET", path, headers=headers)
        res = con.getresponse()
        return res, res.read()

    yield ask
    site.shutdown()
    site.server_close()


def test_what_was_made_and_what_was_sent_the_newest_first(gw, cfg):
    sent = [{"kind": "document", "fileName": "../合約.pdf"}, {"kind": "image", "fileName": ""}]
    gw.answers["artifacts.list"] = {
        "attachments": {
            "sessionId": "s1", "truncated": True,
            "messages": [
                message("user", "m1", 1_798_000_000_000, media=sent),
                message("assistant", "m2", 1_798_000_001_000, [attached()]),
                {"role": "tool"}, "odd",
            ],
        }
    }  # fmt: skip
    got = files.listing(cfg)
    assert [(f["who"], f["file"]["name"], f["id"], f["session"]) for f in got["items"]] == [
        ("them", "報告.docx", "m2", "s1"),
        ("me", ".._合約.pdf", "m1", "s1"),
        ("me", "1 張照片", "m1", "s1"),
    ]
    assert got["items"][0]["file"]["file"] == FID and got["more"] is True


def test_a_matter_nobody_talked_about_yet_is_left_out(gw, cfg):
    gw.answers["artifacts.list"] = {"error": {"code": "NOT_FOUND"}}
    assert files.listing(cfg) == {"items": [], "more": False}


def test_sound_and_film_are_listed_though_openclaw_does_not_say_where(gw, cfg):
    film = {"id": FID.replace("8000", "8001"), "type": "video", "title": "片.mp4"}
    known = {"id": FID, "title": "報告.docx"}
    messages = [message("assistant", "m2", 1_798_000_001_000, [attached()])]
    gw.answers["artifacts.list"] = {
        "artifacts": [known, film, 3, {"id": "../x"}],
        "attachments": {"sessionId": "s1", "messages": messages},
    }
    got = [(f["file"]["name"], f["id"]) for f in files.listing(cfg)["items"]]
    assert got == [("報告.docx", "m2"), ("片.mp4", "")]
    gw.answers["artifacts.list"] = {"artifacts": 3, "attachments": {"messages": 5}}
    assert files.listing(cfg)["items"] == []


def test_only_what_openclaw_keeps_for_the_chat_is_given_in_an_answer():
    odd = attached(fid="/etc/passwd"), attached(fid=None), {"type": "image", "url": "x"}, 3
    svg = attached("a.svg", kind="image/svg+xml")
    png = attached("b\u202egnp.png", kind="image/png", size="1")
    refused = {"type": "attachment_error", "attachment": {"label": "a.html"}}
    row = chat._row(message("assistant", "m", 1, [*odd, svg, png, refused]))
    assert [(g["name"], g["image"], g["size"]) for g in row["given"]] == [
        ("a.svg", False, 3004),
        ("b_gnp.png", True, 0),
        ("a.html", False, 0),
    ]
    assert [bool(g["file"]) for g in row["given"]] == [True, True, False]
    assert chat._row(message("user", "m", 1, [attached()]))["given"] == []


def test_a_file_arrives_whole_and_is_never_a_page_of_ours(gw, cfg, get):
    page = b"<script>1</script>" * 9000
    about = {"title": '報告"\r\nX: 1\ud800.html', "mimeType": "text/html"}
    gw.answers["artifacts.download"] = {"artifact": about, "url": PLACE}
    gw.files[PLACE] = page
    res, body = get(f"/api/file?card=&id={FID}")
    assert (res.status, body) == (200, page)
    assert res.getheader("X-Content-Type-Options") == "nosniff" and res.getheader("X") is None
    kind, name = res.getheader("Content-Disposition").split("; ")
    assert kind == "attachment" and unquote(name) == "filename*=UTF-8''報告___X_ 1_.html"
    asked = [p for m, p in gw.calls if m == "artifacts.download"]
    assert asked == [{"sessionKey": MAIN, "artifactId": FID}]


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example/x?mediaTicket=a", "//evil.example/x", "/api/other?mediaTicket=a",
        PLACE + "\r\nX: 1", "file:///etc/passwd", None, PLACE.replace("/x/", "/gone/"),
    ],
)  # fmt: skip
def test_nothing_but_the_gateways_own_file_is_fetched(gw, get, url):
    gw.answers["artifacts.download"] = {"artifact": {"title": "a"}, "url": url}
    assert get(f"/api/file?id={FID}")[0].status == 404


@pytest.mark.parametrize(
    "asked", ["", "id=../x", "id=artifact_managed_media_x", f"id={FID}&card=x"]
)
def test_an_odd_request_does_not_reach_the_gateway(gw, get, asked):
    assert get(f"/api/file?{asked}")[0].status == 404
    assert not gw.calls


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"}, {"Sec-Fetch-Site": "cross-site"},
        {"Host": "x.ts.net", "Tailscale-User-Login": "x@example.com"},
    ],
)  # fmt: skip
def test_only_the_owner_opens_a_file(gw, get, headers):
    assert get(f"/api/file?id={FID}", **headers)[0].status == 403
    assert not gw.calls


def test_without_openclaw_it_says_so(gw, get):
    gw.close()
    assert get(f"/api/file?id={FID}")[0].status == 503


def test_without_chat_there_is_no_such_page(cfg, get):
    cfg.panel_chat = False
    assert get(f"/api/file?id={FID}")[0].status == 404
