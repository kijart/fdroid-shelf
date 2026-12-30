import hashlib
import logging
import re
from pathlib import Path
from urllib.parse import quote

import requests

from fdroid_shelf.apps import App
from fdroid_shelf.repository import file_name, is_valid_apk, same_content
from fdroid_shelf.settings import Settings

API = "https://api.github.com"
TIMEOUT = 30
CHUNK = 1024 * 1024

log = logging.getLogger(__name__)


class DownloadError(Exception):
    """An app could not be downloaded; the others go on."""


def fetch(app: App, settings: Settings) -> str:
    """Leave the APK of the wanted release in the repository and return its file name."""
    release = _release(app, settings)
    asset = _choose(app, release)
    name = file_name(app, release["tag_name"])
    if any((folder / name).exists() for folder in (settings.repo, settings.rejected)):
        return name
    settings.staging.mkdir(exist_ok=True)
    staged = settings.staging / name
    try:
        _download(asset, staged)
        if not is_valid_apk(staged):
            raise DownloadError(f"{asset['name']} is not a complete, signed APK")
        # fdroidserver refuses to build an index with two identical files.
        if same := same_content(staged, settings.repo):
            same.replace(settings.repo / name)
        else:
            staged.replace(settings.repo / name)
    finally:
        staged.unlink(missing_ok=True)
    log.info("%s: downloaded %s", app.name, release["tag_name"])
    return name


def get_json(path: str, settings: Settings) -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    response = _get(f"{API}/{path}", headers=headers)
    try:
        return response.json()
    except ValueError as error:
        raise DownloadError(f"unexpected answer from GitHub to {path}") from error


def _release(app: App, settings: Settings) -> dict:
    which = f"tags/{quote(app.version, safe='')}" if app.version else "latest"
    return get_json(f"repos/{app.github}/releases/{which}", settings)


def _choose(app: App, release: dict) -> dict:
    apks = [asset for asset in release["assets"] if asset["name"].lower().endswith(".apk")]
    matches = [a for a in apks if app.apk is None or re.fullmatch(app.apk, a["name"])]
    if len(matches) == 1:
        return matches[0]
    found = ", ".join(asset["name"] for asset in apks) or "none"
    problem = "no APK matches" if not matches else "several APKs match; set or adjust apk"
    raise DownloadError(f"{release['tag_name']}: {problem}. APKs in the release: {found}")


def _download(asset: dict, target: Path) -> None:
    response = _get(asset["browser_download_url"], stream=True)
    checksum = hashlib.sha256()
    try:
        with target.open("wb") as file:
            for chunk in response.iter_content(CHUNK):
                file.write(chunk)
                checksum.update(chunk)
    except requests.RequestException as error:
        raise DownloadError(f"{asset['name']}: {error}") from error
    expected = asset.get("digest")
    if expected and expected != f"sha256:{checksum.hexdigest()}":
        raise DownloadError(f"{asset['name']}: the checksum is not the one GitHub publishes")


def _get(url: str, **options) -> requests.Response:
    try:
        response = requests.get(url, timeout=TIMEOUT, **options)
    except requests.RequestException as error:
        raise DownloadError(f"GitHub cannot be reached: {error}") from error
    if response.status_code in (403, 429) and response.headers.get("X-RateLimit-Remaining") == "0":
        raise DownloadError("request limit of GitHub reached; it is higher with GITHUB_TOKEN")
    if response.status_code != 200:
        raise DownloadError(f"GitHub answered {response.status_code} to {url}")
    return response
