from dataclasses import replace
from urllib.parse import urlsplit

import pytest

from fdroid_shelf.apps import App
from fdroid_shelf.github import DownloadError, fetch

NEWPIPE = ["NewPipe_v0.29.3.apk", "NewPipe_v0.29.3_apksigner31.apk"]


def names(folder):
    return sorted(path.name for path in folder.glob("*")) if folder.exists() else []


def test_apk_of_the_latest_release_is_published(hub, settings):
    hub.release("v1.0", "app.apk", "app.apk.sha256", "source.zip")
    assert fetch(App("app", "a/b"), settings).file == "app_v1.0.apk"
    assert (settings.repo / "app_v1.0.apk").read_bytes() == b"v1.0 app.apk"
    assert names(settings.staging) == []


def test_pinned_tag(hub, settings):
    hub.release("v0.14.2", "app.apk", latest=False)
    hub.release("v0.15.0", "app.apk")
    assert fetch(App("app", "a/b", version="v0.14.2"), settings).file == "app_v0.14.2.apk"


def test_tag_is_made_safe(hub, settings):
    hub.release("release/2.0 beta", "app.apk")
    assert fetch(App("app", "a/b"), settings).file == "app_release-2.0-beta.apk"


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
    (getattr(settings, folder) / "app_v1.0.apk").write_bytes(b"v1.0 app.apk")
    assert fetch(App("app", "a/b"), settings).file == "app_v1.0.apk"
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
    hub.files = dict.fromkeys(hub.files, b"something else")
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
    with pytest.raises(DownloadError, match="FDROID_GITHUB_TOKEN"):
        fetch(App("app", "a/b"), settings)


def test_private_repository_needs_the_token(hub, settings):
    hub.release("v1.0", "app.apk")
    hub.private = True
    with pytest.raises(DownloadError, match="FDROID_GITHUB_TOKEN"):
        fetch(App("app", "a/b"), settings)
    fetch(App("app", "a/b"), replace(settings, github_token="t0ken"))
    assert (settings.repo / "app_v1.0.apk").read_bytes() == b"v1.0 app.apk"


def test_api_is_asked_for_the_content_of_the_apk(hub, settings):
    hub.release("v1.0", "app.apk")
    fetch(App("app", "a/b"), replace(settings, github_token="t0ken"))
    [accept] = [headers["Accept"] for url, headers in hub.requests if "/assets/" in url]
    assert accept == "application/octet-stream"


def test_expired_token_is_explained(hub, settings):
    hub.status = 401
    with pytest.raises(DownloadError, match="FDROID_GITHUB_TOKEN is not valid or has expired"):
        fetch(App("app", "a/b"), replace(settings, github_token="t0ken"))


@pytest.mark.parametrize("digest", [True, False])
def test_corrected_filter_downloads_the_other_apk(hub, settings, digest):
    hub.release("v1.0", "app-x86.apk", "app-arm64.apk", digest=digest)
    fetch(App("app", "a/b", apk="app-x86.apk"), settings)
    fetch(App("app", "a/b", apk="app-arm64.apk"), settings)
    assert (settings.repo / "app_v1.0.apk").read_bytes() == b"v1.0 app-arm64.apk"
    assert names(settings.repo) == ["app_v1.0.apk"]


def test_replaced_file_of_the_same_tag_is_downloaded(hub, settings):
    app = App("app", "a/b", version="nightly")
    hub.release("nightly", "app.apk", content=b"monday")
    fetch(app, settings)
    hub.release("nightly", "app.apk", content=b"friday")
    fetch(app, settings)
    assert (settings.repo / "app_nightly.apk").read_bytes() == b"friday"
