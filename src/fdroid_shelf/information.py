import logging
import re
import shutil
from pathlib import Path
from urllib.parse import quote

from fdroid_shelf.apps import App
from fdroid_shelf.github import download_file, get_json
from fdroid_shelf.repository import Published
from fdroid_shelf.settings import Settings

ANDROID = Path("fastlane/metadata/android")
SUMMARY = "short_description.txt"

log = logging.getLogger(__name__)


def fetch_information(app: App, tag: str, apk: Published, settings: Settings) -> bool:
    """Copy the icon and texts that the project publishes; tell whether anything changed.

    They go to build/, one of the two places where fdroidserver looks. The other one, metadata/, has
    priority and belongs to the files added by hand.
    """
    # The tags of another repository may not match the releases of the app.
    repository, ref = (app.info, "HEAD") if app.info else (app.github, tag)
    folder = settings.fdroid / "build" / apk.package
    marker = folder / ".release"
    release = f"{repository} {tag} {' '.join(settings.locales)}"
    if marker.exists() and marker.read_text(encoding="utf-8") == release:
        return False

    staged = settings.staging / f"{apk.package}.information"
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    tree = get_json(f"repos/{repository}/git/trees/{quote(ref, safe='')}?recursive=1", settings)
    for path, name in _wanted(tree["tree"], settings.locales, apk.version_code).items():
        target = staged / name
        target.parent.mkdir(parents=True, exist_ok=True)
        download_file(repository, ref, path, target, settings)
    if not list(staged.glob(f"*/{SUMMARY}")):
        _use_repository_description(repository, staged / settings.locales[0], settings)

    current = folder / ANDROID
    shutil.rmtree(current, ignore_errors=True)
    current.parent.mkdir(parents=True, exist_ok=True)
    staged.replace(current)
    _fill_source_code(repository, settings.metadata / f"{apk.package}.yml")
    marker.write_text(release, encoding="utf-8")
    log.info("%s: icon and texts of %s updated", app.name, tag)
    return True


def _wanted(tree: list[dict], locales: tuple[str, ...], version_code: int) -> dict[str, str]:
    """Map each useful file of the project to its path inside the metadata folder."""
    pattern = re.compile(
        rf"((?:.+/)?{ANDROID}/|metadata/)"
        rf"((?:{'|'.join(map(re.escape, locales))})/"
        r"(?:(?:title|short_description|full_description)\.txt"
        r"|images/(?:icon|featureGraphic)\.(?:png|jpe?g)"
        r"|images/phoneScreenshots/[^/]+\.(?:png|jpe?g)"
        rf"|changelogs/{version_code}\.txt))"
    )
    matches = [
        match
        for entry in tree
        if entry["mode"].startswith("100") and (match := pattern.fullmatch(entry["path"]))
    ]
    if not matches:
        return {}
    root = min((match[1] for match in matches), key=lambda prefix: (prefix.count("/"), prefix))
    return {match[0]: match[2] for match in matches if match[1] == root}


def _use_repository_description(repository: str, folder: Path, settings: Settings) -> None:
    if description := get_json(f"repos/{repository}", settings).get("description"):
        folder.mkdir(exist_ok=True)
        (folder / SUMMARY).write_text(description, encoding="utf-8")


def _fill_source_code(repository: str, metadata: Path) -> None:
    if not metadata.exists():
        return
    text = metadata.read_text(encoding="utf-8")
    line = f"SourceCode: https://github.com/{repository}"
    filled = re.sub(r"^SourceCode:[ \t]*(?:''|\"\")?[ \t]*$", line, text, flags=re.MULTILINE)
    if filled != text:
        metadata.write_text(filled, encoding="utf-8")
