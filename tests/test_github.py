import hashlib
from dataclasses import replace
from urllib.parse import urlsplit

import pytest
import requests

from fdroid_shelf import github
from fdroid_shelf.apps import App
from fdroid_shelf.github import DownloadError, fetch
from fdroid_shelf.signing import prepare

NEWPIPE = ["NewPipe_v0.29.3.apk", "NewPipe_v0.29.3_apksigner31.apk"]


class FakeGitHub:
    """Answers the requests of the program with one release per tag."""

    def __init__(self):
        self.requests = []
        self.releases = {}
        self.files = {}
        self.status = 200
        self.headers = {}
        self.cut = False

    def release(self, tag, *names, repo="a/b", digest=True, latest=True):
        assets = []
        for name in names:
            url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
            content = f"{tag} {name}".encode()
            self.files[url] = content
            assets.append(
                {
                    "name": name,
                    "browser_download_url": url,
                    "size": len(content),
                    "digest": f"sha256:{hashlib.sha256(content).hexdigest()}" if digest else None,
                }
            )
        body = {"tag_name": tag, "assets": assets}
        base = f"https://api.github.com/repos/{repo}/releases"
        self.releases[f"{base}/tags/{tag}"] = body
        if latest:
            self.releases[f"{base}/latest"] = body

    def get(self, url, headers=None, timeout=None, stream=False):
        assert timeout
        self.requests.append((url, headers or {}))
        response = requests.Response()
        response.url = url
        response.status_code = self.status
        response.headers.update(self.headers)
        if url in self.releases:
            body = self.releases[url]
            response.json = lambda: body
        elif url in self.files:
            response.iter_content = lambda size: self._chunks(self.files[url])
        elif self.status == 200:
            response.status_code = 404
        response.raw = response._content = b""
        return response

    def _chunks(self, content):
        yield content[:5]
        if self.cut:
            raise requests.ConnectionError("connection lost")
        yield content[5:]

    def downloads(self):
        return [url for url, _ in self.requests if "/download/" in url]


@pytest.fixture
def hub(monkeypatch, settings, fake_run):
    prepare(settings)
    fake = FakeGitHub()
    monkeypatch.setattr(github.requests, "get", fake.get)
    return fake


def names(folder):
    return sorted(path.name for path in folder.glob("*")) if folder.exists() else []


def test_apk_of_the_latest_release_is_published(hub, settings):
    hub.release("v1.0", "app.apk", "app.apk.sha256", "source.zip")
    assert fetch(App("app", "a/b"), settings) == "app_v1.0.apk"
    assert (settings.repo / "app_v1.0.apk").read_bytes() == b"v1.0 app.apk"
    assert names(settings.staging) == []


def test_pinned_tag(hub, settings):
    hub.release("v0.14.2", "app.apk", latest=False)
    hub.release("v0.15.0", "app.apk")
    assert fetch(App("app", "a/b", version="v0.14.2"), settings) == "app_v0.14.2.apk"


def test_tag_is_made_safe(hub, settings):
    hub.release("release/2.0 beta", "app.apk")
    assert fetch(App("app", "a/b"), settings) == "app_release-2.0-beta.apk"


def test_several_apks_without_filter_lists_them(hub, settings):
    hub.release("v0.29.3", *NEWPIPE)
    with pytest.raises(DownloadError) as error:
        fetch(App("newpipe", "a/b"), settings)
    assert all(name in str(error.value) for name in NEWPIPE)


def test_filter_must_match_the_whole_name(hub, settings):
    hub.release("v0.29.3", *NEWPIPE)
    fetch(App("newpipe", "a/b", apk=r"NewPipe_v[\d.]+\.apk"), settings)
    assert [url.rsplit("/", 1)[1] for url in hub.downloads()] == [NEWPIPE[0]]


def test_no_match_lists_what_there_is(hub, settings):
    hub.release("v0.29.3", *NEWPIPE)
    with pytest.raises(DownloadError, match=r"NewPipe_v0\.29\.3\.apk"):
        fetch(App("newpipe", "a/b", apk="other"), settings)


@pytest.mark.parametrize("folder", ["repo", "rejected"])
def test_known_version_is_not_downloaded_again(hub, settings, folder):
    hub.release("v1.0", "app.apk")
    getattr(settings, folder).mkdir(exist_ok=True)
    (getattr(settings, folder) / "app_v1.0.apk").touch()
    assert fetch(App("app", "a/b"), settings) == "app_v1.0.apk"
    assert hub.downloads() == []


def test_identical_manual_apk_takes_the_new_name(hub, settings):
    hub.release("v1.0", "app.apk")
    (settings.repo / "manual_app_12345678.apk").write_bytes(b"v1.0 app.apk")
    fetch(App("app", "a/b"), settings)
    assert names(settings.repo) == ["app_v1.0.apk"]


def test_release_without_checksum_is_accepted(hub, settings):
    hub.release("v1.0", "app.apk", digest=False)
    fetch(App("app", "a/b"), settings)
    assert names(settings.repo) == ["app_v1.0.apk"]


def assert_nothing_is_left(settings):
    assert names(settings.repo) == [] and names(settings.staging) == []


def test_wrong_checksum_leaves_nothing(hub, settings):
    hub.release("v1.0", "app.apk")
    [url] = hub.files
    hub.files[url] = b"something else"
    with pytest.raises(DownloadError, match="checksum"):
        fetch(App("app", "a/b"), settings)
    assert_nothing_is_left(settings)


def test_cut_download_leaves_nothing(hub, settings):
    hub.release("v1.0", "app.apk")
    hub.cut = True
    with pytest.raises(DownloadError, match="connection lost"):
        fetch(App("app", "a/b"), settings)
    assert_nothing_is_left(settings)


def test_invalid_signature_leaves_nothing(hub, settings, fake_run):
    hub.release("v1.0", "app.apk")
    fake_run.fail("verify")
    with pytest.raises(DownloadError, match="signed"):
        fetch(App("app", "a/b"), settings)
    assert_nothing_is_left(settings)


def test_token_is_sent_only_to_the_api_host(hub, settings):
    hub.release("v1.0", "app.apk")
    fetch(App("app", "a/b"), replace(settings, github_token="t0ken"))
    sent_to = {urlsplit(url).hostname for url, headers in hub.requests if "t0ken" in str(headers)}
    assert sent_to == {"api.github.com"}


def test_missing_release_is_explained(hub, settings):
    with pytest.raises(DownloadError, match="a/b"):
        fetch(App("app", "a/b"), settings)


def test_request_limit_names_the_token(hub, settings):
    hub.status, hub.headers = 403, {"X-RateLimit-Remaining": "0"}
    with pytest.raises(DownloadError, match="GITHUB_TOKEN"):
        fetch(App("app", "a/b"), settings)
