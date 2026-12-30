import fcntl
import logging

from fdroid_shelf.apps import App, load_apps
from fdroid_shelf.github import DownloadError, fetch
from fdroid_shelf.repository import build_index, clean, collect, pin_signers, reject
from fdroid_shelf.settings import ConfigError, Settings

log = logging.getLogger(__name__)


def update(settings: Settings) -> bool:
    """Run one full update and tell whether everything went well."""
    with (settings.fdroid / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apps, problems = _load(settings)
        for app in apps:
            try:
                fetch(app, settings)
            except (DownloadError, OSError) as error:
                problems.append(f"{app.name}: {error}")
        problems += collect(settings)
        published = build_index(settings)
        if pin_signers(settings, published):
            published = build_index(settings)
        problems += reject(settings, published)
        if clean(settings, published, apps):
            published = build_index(settings)
    for problem in problems:
        log.error(" ".join(problem.split()))
    apps = len({apk.package for apk in published})
    log.info("index ready: %d apps, %d APKs", apps, len(published))
    return not problems


def _load(settings: Settings) -> tuple[list[App], list[str]]:
    try:
        return load_apps(settings.apps_file), []
    except ConfigError as error:
        return [], [str(error)]
