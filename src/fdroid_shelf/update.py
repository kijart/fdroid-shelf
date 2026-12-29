import fcntl
import logging

from fdroid_shelf.repository import build_index, clean, collect
from fdroid_shelf.settings import Settings

log = logging.getLogger(__name__)


def update(settings: Settings) -> bool:
    """Run one full update and tell whether everything went well."""
    with (settings.fdroid / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        problems = collect(settings)
        published = build_index(settings)
        if clean(settings, published):
            published = build_index(settings)
    for problem in problems:
        log.error(problem)
    apps = len({apk.package for apk in published})
    log.info("index ready: %d apps, %d APKs", apps, len(published))
    return not problems
