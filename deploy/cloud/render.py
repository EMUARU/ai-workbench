"""Write the text that goes into DigitalOcean's "user data" box for the trial host.

    python deploy/cloud/render.py --ref <commit on main> > user-data.yaml

The text holds no sign-in. It does hold the phone-push topic, which works like a
password, so keep the output out of this public repo.
"""

from __future__ import annotations

import argparse
import re
import secrets

REPO = "https://github.com/emuaru/ai-workbench.git"
TOPIC = re.compile(r"[A-Za-z0-9_-]{24,64}")
TEMPLATE = """\
#cloud-config
# AI Workbench 雲端試用主機。整段貼進 DigitalOcean 的 user data。含推播頻道，不要公開。
write_files:
  - path: /etc/ai-workbench/cloud.env
    permissions: "0644"
    content: |
      NTFY_TOPIC={topic}
runcmd:
  - ["sh", "-c", "{start}"]
"""

# One chain: cloud-init runs every runcmd line even when an earlier one failed, so a failed
# checkout must not reach the installer. --no-checkout leaves no unreviewed files either.
START = " && ".join(
    (
        "(command -v git || (apt-get update -qq && apt-get install -y -qq git))",
        "git clone --quiet --no-checkout {repo} /opt/ai-workbench",
        "git -C /opt/ai-workbench checkout --quiet --detach {ref}",
        "bash /opt/ai-workbench/deploy/cloud/install.sh",
    )
)


def new_topic() -> str:
    return "aiw-cloud-" + secrets.token_urlsafe(24)


def render(ref: str, topic: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", ref):
        raise ValueError("ref must be a full commit id, so the host runs reviewed code")
    if not TOPIC.fullmatch(topic):
        raise ValueError("topic must be 24 to 64 letters, digits, _ or -")
    return TEMPLATE.format(topic=topic, start=START.format(repo=REPO, ref=ref))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ref", required=True, help="full commit id on main")
    parser.add_argument("--topic", default="", help="phone-push topic (default: a new one)")
    args = parser.parse_args(argv)
    try:
        print(render(args.ref, args.topic or new_topic()), end="")
    except ValueError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
