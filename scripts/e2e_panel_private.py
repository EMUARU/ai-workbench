"""The private page in a real browser, with a fingerprint reader made up by the browser and a
real OpenClaw with a fake model (docs/panel.md, ADR 0034).

    python scripts/e2e_panel_private.py --openclaw <install folder>/openclaw.mjs [--node NODE]

The Gateway, the panel and all records live in a temporary folder: the owner's OpenClaw is
not touched and no real model is called. The browser part is e2e_panel_private_page.mjs.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from e2e_cards import Model
from e2e_per_turn import Lab, seconds

from ai_workbench.panel import server
from ai_workbench.secretary.config import SecretaryConfig

PAGE = Path(__file__).with_name("e2e_panel_private_page.mjs")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    p.add_argument("--shots", default="", help="folder for pictures of the page")
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="private-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        lab.write_config(model.server_address[1])
        cfg = SecretaryConfig(
            openclaw_config=str(lab.config), state_dir=str(Path(tmp) / "secretary"),
            commitments_file=str(Path(tmp) / "commitments.jsonl"),
            incident_dir=str(Path(tmp) / "incidents"),
            panel_chat=True, panel_private="lock",
        )  # fmt: skip
        server.check(cfg)
        site = server.make(cfg, 0)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        try:
            lab.start(args.start_wait)
            url = f"http://localhost:{site.server_address[1]}/"
            return subprocess.run(  # noqa: S603
                [args.node, str(PAGE), url, args.shots], timeout=300, check=False
            ).returncode
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()


if __name__ == "__main__":
    sys.exit(main())
