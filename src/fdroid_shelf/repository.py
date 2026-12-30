import filecmp
import hashlib
import json
import logging
import re
import shutil
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from fdroid_shelf import commands
from fdroid_shelf.apps import App
from fdroid_shelf.settings import Settings

INDEX = "index-v2.json"

log = logging.getLogger(__name__)


class IndexingError(Exception):
    """fdroidserver could not build the index; the previous one is still in place."""


@dataclass(frozen=True)
class Published:
    package: str
    version_code: int
    signer: str
    file: str


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", text).strip("-.")


def file_name(app: App, tag: str) -> str:
    return f"{app.name}_{safe_name(tag)}.apk"


def is_valid_apk(path: Path) -> bool:
    return commands.run(["apksigner", "verify", str(path)]).returncode == 0


def collect(settings: Settings) -> list[str]:
    """Move the APKs of the drop folder to the repository and return the problems found."""
    problems = []
    for path in sorted(settings.drop.iterdir()):
        if path.name.startswith(".") or path.suffix.lower() != ".apk" or not path.is_file():
            continue
        try:
            if is_valid_apk(path):
                _publish(settings, path)
            else:
                problems.append(f"{path.name}: not a complete, signed APK; left in the folder")
        except OSError as error:
            problems.append(f"{path.name}: {error}")
    return problems


def _publish(settings: Settings, path: Path) -> None:
    # fdroidserver refuses to build an index with two identical files.
    if same := same_content(path, settings.repo):
        path.unlink()
        log.info("%s: already published as %s", path.name, same.name)
        return
    stem = safe_name(path.stem) or "app"
    name = f"manual_{stem}_{sha256(path)[:8]}.apk"
    # Staged elsewhere because fdroidserver also indexes unknown files left in repo/.
    settings.staging.mkdir(exist_ok=True)
    staged = settings.staging / name
    shutil.copyfile(path, staged)
    staged.replace(settings.repo / name)
    path.unlink()
    log.info("%s: added as %s", path.name, name)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def same_content(path: Path, folder: Path) -> Path | None:
    matches = (apk for apk in folder.glob("*.apk") if filecmp.cmp(path, apk, shallow=False))
    return next(matches, None)


def build_index(settings: Settings) -> list[Published]:
    result = commands.run(["fdroid", "update", "--create-metadata"], cwd=settings.fdroid)
    if result.returncode != 0:
        raise IndexingError(f"fdroid update failed: {(result.stdout + result.stderr).strip()}")
    if not (settings.repo / INDEX).exists():
        raise IndexingError(f"fdroid update did not create {settings.repo / INDEX}")
    return _read_index(settings)


def build_index_without_broken(settings: Settings) -> tuple[list[Published], list[str]]:
    """Build the index leaving out the new APKs that make fdroidserver fail.

    fdroidserver stops at the first APK it cannot process, without saying which one it is.
    """
    _restore_suspects(settings)
    try:
        return build_index(settings), []
    except IndexingError:
        indexed = settings.repo / INDEX
        known = {apk.file for apk in _read_index(settings)} if indexed.exists() else set()
        suspects = [apk for apk in sorted(settings.repo.glob("*.apk")) if apk.name not in known]
        if not suspects:
            raise
    problems = []
    settings.suspects.mkdir(exist_ok=True)
    for apk in suspects:
        apk.replace(settings.suspects / apk.name)
    try:
        published = build_index(settings)
        for apk in suspects:
            (settings.suspects / apk.name).replace(apk)
            try:
                published = build_index(settings)
            except IndexingError:
                settings.rejected.mkdir(exist_ok=True)
                apk.replace(settings.rejected / apk.name)
                problems.append(f"{apk.name}: moved to rejected/, fdroidserver cannot process it")
    finally:
        _restore_suspects(settings)
    return published, problems


def _restore_suspects(settings: Settings) -> None:
    for apk in settings.suspects.glob("*.apk"):
        apk.replace(settings.repo / apk.name)


def _read_index(settings: Settings) -> list[Published]:
    index_file = settings.repo / INDEX
    index = json.loads(index_file.read_text(encoding="utf-8"))
    return [
        Published(
            package=package,
            version_code=version["manifest"]["versionCode"],
            signer=version["manifest"]["signer"]["sha256"][0],
            file=version["file"]["name"].removeprefix("/"),
        )
        for package, app in index["packages"].items()
        for version in app["versions"].values()
    ]


def pin_signers(settings: Settings, published: list[Published]) -> bool:
    """Accept from now on only the current signer of each new app; tell whether any was new."""
    first: dict[str, Published] = {}
    for apk in sorted(published, key=lambda apk: apk.version_code):
        first.setdefault(apk.package, apk)
    changed = False
    for package, apk in first.items():
        path = settings.metadata / f"{package}.yml"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if re.search(r"^AllowedAPKSigningKeys\s*:", text, re.MULTILINE):
            continue
        separator = "\n" if text and not text.endswith("\n") else ""
        with path.open("a", encoding="utf-8") as file:
            file.write(f"{separator}AllowedAPKSigningKeys: {apk.signer}\n")
        log.info("%s: only APKs signed with %s are accepted from now on", package, apk.signer)
        changed = True
    return changed


def reject(settings: Settings, published: list[Published]) -> list[str]:
    """Move the APKs that are not in the index out of the public folder."""
    known = {apk.file for apk in published}
    problems = []
    for path in sorted(settings.repo.glob("*.apk")):
        if path.name in known:
            continue
        settings.rejected.mkdir(exist_ok=True)
        path.replace(settings.rejected / path.name)
        problems.append(f"{path.name}: moved to rejected/, its signature or format is not accepted")
    return problems


def clean(
    settings: Settings, published: list[Published], apps: Sequence[App] = (), keep: int = 3
) -> bool:
    """Remove the versions that are not wanted any more and tell whether there were any.

    Each package keeps its newest versions. An app pinned to a version keeps only that one, once it
    is published.
    """
    files = {apk.file for apk in published}
    pinned = {
        app.name: file
        for app in apps
        if app.version and (file := file_name(app, app.version)) in files
    }
    versions = defaultdict(list)
    for apk in published:
        versions[apk.package].append(apk)
    removed = False
    for apks in versions.values():
        newest = sorted({apk.version_code for apk in apks}, reverse=True)[:keep]
        for apk in apks:
            if pin := pinned.get(apk.file.split("_")[0]):
                wanted = apk.file == pin
            else:
                wanted = apk.version_code in newest
            if not wanted:
                (settings.repo / apk.file).unlink(missing_ok=True)
                log.info("%s: removed, it is an old version", apk.file)
                removed = True
    return removed
