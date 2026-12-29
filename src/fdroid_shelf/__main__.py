import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path

from fdroid_shelf.repository import IndexingError
from fdroid_shelf.settings import ConfigError, Settings, load_settings
from fdroid_shelf.signing import prepare
from fdroid_shelf.update import update

LAST_RUN = Path("/tmp/last-run")
HEALTH_MARGIN = 600

log = logging.getLogger("fdroid_shelf")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fdroid-shelf")
    parser.add_argument("command", choices=["run", "update", "healthcheck"])
    command = parser.parse_args(argv).command
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        settings = load_settings(os.environ)
        if command == "healthcheck":
            return 0 if _is_recent(settings) else 1
        if command == "update":
            return 0 if _update(settings) else 1
        return _run(settings)
    except ConfigError as error:
        print(f"fdroid-shelf: {' '.join(str(error).split())}", file=sys.stderr)
        return 1


def _run(settings: Settings) -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    prepare(settings)
    while True:
        _update(settings)
        time.sleep(settings.interval)


def _update(settings: Settings) -> bool:
    try:
        succeeded = update(settings)
    except (IndexingError, OSError) as error:
        log.error(error)
        return False
    LAST_RUN.touch()
    return succeeded


def _is_recent(settings: Settings) -> bool:
    try:
        age = time.time() - LAST_RUN.stat().st_mtime
    except FileNotFoundError:
        return False
    return age < 2 * settings.interval + HEALTH_MARGIN


if __name__ == "__main__":
    sys.exit(main())
