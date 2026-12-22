"""Is the background watcher (``secretary watch``) running?

The watcher holds an operating-system file lock for as long as it lives. The system
drops that lock when the process ends for any reason, so there is no stale pid file to
misread, and a second watcher cannot run next to the first.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import locked

# A look by ``alive`` holds the lock for a moment; a starting watcher waits that out.
START_WAIT_S = 5.0
# Another look holds it for a moment too; only a watcher holds it this long.
LOOK_S = 0.5


def _path(cfg: SecretaryConfig) -> Path:
    return Path(cfg.state_dir) / "watch"


@contextmanager
def running(cfg: SecretaryConfig) -> Iterator[None]:
    """Held by the watcher for life. Raises TimeoutError when another one is running."""
    with locked(_path(cfg), START_WAIT_S):
        yield


def alive(cfg: SecretaryConfig) -> bool:
    try:
        with locked(_path(cfg), LOOK_S):
            return False
    except TimeoutError:
        return True
