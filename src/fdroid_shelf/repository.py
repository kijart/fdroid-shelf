import filecmp
import hashlib
import json
import logging
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from fdroid_shelf import commands
from fdroid_shelf.settings import Settings

log = logging.getLogger(__name__)


class IndexingError(Exception):
    """fdroidserver could not build the index; the previous one is still in place."""


@dataclass(frozen=True)
class Published:
    package: str
    version_code: int
    signer: str
    file: str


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
    if same := _same_content(path, settings.repo):
        path.unlink()
        log.info("%s: already published as %s", path.name, same.name)
        return
    with path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    stem = re.sub(r"[^A-Za-z0-9.]+", "-", path.stem).strip("-.") or "app"
    name = f"manual_{stem}_{checksum[:8]}.apk"
    # Staged elsewhere because fdroidserver also indexes unknown files left in repo/.
    settings.staging.mkdir(exist_ok=True)
    staged = settings.staging / name
    shutil.copyfile(path, staged)
    staged.replace(settings.repo / name)
    path.unlink()
    log.info("%s: added as %s", path.name, name)


def _same_content(path: Path, folder: Path) -> Path | None:
    matches = (apk for apk in folder.glob("*.apk") if filecmp.cmp(path, apk, shallow=False))
    return next(matches, None)


def build_index(settings: Settings) -> list[Published]:
    result = commands.run(["fdroid", "update", "--create-metadata"], cwd=settings.fdroid)
    if result.returncode != 0:
        raise IndexingError(f"fdroid update failed: {(result.stdout + result.stderr).strip()}")
    index_file = settings.repo / "index-v2.json"
    if not index_file.exists():
        return []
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


def clean(settings: Settings, published: list[Published], keep: int = 3) -> bool:
    """Remove the versions older than the newest ones and tell whether there were any."""
    versions = defaultdict(list)
    for apk in published:
        versions[apk.package].append(apk)
    removed = False
    for apks in versions.values():
        newest = sorted({apk.version_code for apk in apks}, reverse=True)[:keep]
        for apk in apks:
            if apk.version_code not in newest:
                (settings.repo / apk.file).unlink(missing_ok=True)
                log.info("%s: removed, only %d versions are kept", apk.file, keep)
                removed = True
    return removed
