import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import requests

from fdroid_shelf.apps import App
from fdroid_shelf.repository import file_name, is_valid_apk, same_content, sha256
from fdroid_shelf.settings import Settings

API = "https://api.github.com"
TIMEOUT = 30
CHUNK = 1024 * 1024

log = logging.getLogger(__name__)


class DownloadError(Exception):
    """An app could not be downloaded; the others go on."""


@dataclass(frozen=True)
class Release:
    tag: str
    file: str


def fetch(app: App, settings: Settings) -> Release:
    """Leave the APK of the wanted release in the repository, unless it is already known."""
    release = _release(app, settings)
    asset = _choose(app, release)
    tag = release["tag_name"]
    name = file_name(app, tag)
    if any(_is_current(folder / name, asset) for folder in (settings.repo, settings.rejected)):
        return Release(tag, name)
    settings.staging.mkdir(exist_ok=True)
    staged = settings.staging / name
    try:
        _download(asset, staged, settings)
        if not is_valid_apk(staged):
            raise DownloadError(f"{asset['name']} is not a complete, signed APK")
        # fdroidserver refuses to build an index with two identical files.
        if same := same_content(staged, settings.repo):
            same.replace(settings.repo / name)
        else:
            staged.replace(settings.repo / name)
    finally:
        staged.unlink(missing_ok=True)
    log.info("%s: downloaded %s", app.name, tag)
    return Release(tag, name)


def _is_current(path: Path, asset: dict) -> bool:
    """Tell whether a file is that asset: the tag is the same after changing the filter of the app
    or when a project replaces the files of a release.
    """
    if not path.exists() or path.stat().st_size != asset["size"]:
        return False
    digest = asset.get("digest")
    return not digest or digest == f"sha256:{sha256(path)}"


def get_json(path: str, settings: Settings) -> dict:
    response = _get(f"{API}/{path}", _headers(settings, "application/vnd.github+json"))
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


def download_file(repository: str, ref: str, path: str, target: Path, settings: Settings) -> None:
    """Download one file of a repository, as it was in a tag."""
    if settings.github_token:
        url = f"{API}/repos/{repository}/contents/{quote(path)}?ref={quote(ref, safe='')}"
        _save(url, target, _headers(settings, "application/vnd.github.raw+json"))
    else:
        _save(f"https://raw.githubusercontent.com/{repository}/{quote(ref)}/{quote(path)}", target)


def _download(asset: dict, target: Path, settings: Settings) -> None:
    if settings.github_token:
        headers = _headers(settings, "application/octet-stream")
        checksum = _save(asset["url"], target, headers)
    else:
        checksum = _save(asset["browser_download_url"], target)
    expected = asset.get("digest")
    if expected and expected != f"sha256:{checksum}":
        raise DownloadError(f"{asset['name']}: the checksum is not the one GitHub publishes")


def _save(url: str, target: Path, headers: dict[str, str] | None = None) -> str:
    """Download a file and return its SHA-256."""
    response = _get(url, headers, stream=True)
    checksum = hashlib.sha256()
    try:
        with target.open("wb") as file:
            for chunk in response.iter_content(CHUNK):
                file.write(chunk)
                checksum.update(chunk)
    except requests.RequestException as error:
        raise DownloadError(f"{target.name}: {error}") from error
    return checksum.hexdigest()


def _headers(settings: Settings, accept: str) -> dict[str, str]:
    headers = {"Accept": accept}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


def _get(
    url: str, headers: dict[str, str] | None = None, stream: bool = False
) -> requests.Response:
    try:
        response = requests.get(url, headers=headers, timeout=TIMEOUT, stream=stream)
    except requests.RequestException as error:
        raise DownloadError(f"GitHub cannot be reached: {error}") from error
    if response.status_code in (403, 429) and response.headers.get("X-RateLimit-Remaining") == "0":
        raise DownloadError("request limit of GitHub reached; FDROID_GITHUB_TOKEN raises it")
    if response.status_code == 401:
        raise DownloadError("FDROID_GITHUB_TOKEN is not valid or has expired")
    if response.status_code == 404:
        raise DownloadError(f"{url} not found; if private, FDROID_GITHUB_TOKEN needs access")
    if response.status_code != 200:
        raise DownloadError(f"GitHub answered {response.status_code} to {url}")
    return response
