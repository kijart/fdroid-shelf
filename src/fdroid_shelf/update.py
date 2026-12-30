import fcntl
import logging

from fdroid_shelf.apps import App, load_apps
from fdroid_shelf.github import DownloadError, Release, fetch
from fdroid_shelf.information import fetch_information
from fdroid_shelf.repository import (
    Published,
    build_index,
    build_index_without_broken,
    clean,
    collect,
    pin_signers,
    reject,
)
from fdroid_shelf.settings import ConfigError, Settings

log = logging.getLogger(__name__)


def update(settings: Settings) -> bool:
    """Run one full update and tell whether everything went well."""
    with (settings.fdroid / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apps, problems = _load(settings)
        releases = []
        for app in apps:
            try:
                releases.append((app, fetch(app, settings)))
            except (DownloadError, OSError) as error:
                problems.append(f"{app.name}: {error}")
        problems += collect(settings)
        published, broken = build_index_without_broken(settings)
        problems += broken
        if pin_signers(settings, published):
            published = build_index(settings)
        problems += reject(settings, published)
        informed = _inform(settings, releases, published)
        if clean(settings, published, apps) or informed:
            published = build_index(settings)
    for problem in problems:
        log.error(" ".join(problem.split()))
    apps = len({apk.package for apk in published})
    log.info("index ready: %d apps, %d APKs", apps, len(published))
    return not problems


def _inform(
    settings: Settings, releases: list[tuple[App, Release]], published: list[Published]
) -> bool:
    apks = {apk.file: apk for apk in published}
    changed = False
    for app, release in releases:
        if not (apk := apks.get(release.file)):
            continue
        try:
            changed |= fetch_information(app, release.tag, apk, settings)
        except (DownloadError, OSError) as error:
            log.warning("%s: icon and texts not updated: %s", app.name, error)
    return changed


def _load(settings: Settings) -> tuple[list[App], list[str]]:
    try:
        return load_apps(settings.apps_file), []
    except ConfigError as error:
        return [], [str(error)]
