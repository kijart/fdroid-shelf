from dataclasses import replace

import pytest

from fdroid_shelf.apps import App
from fdroid_shelf.github import DownloadError
from fdroid_shelf.information import fetch_information
from fdroid_shelf.repository import Published

APP = App("app", "a/b")
APK = Published("org.example.app", 7, "ab" * 32, "app_v1.apk")
ANDROID = "fastlane/metadata/android"


@pytest.fixture
def folder(settings):
    return settings.fdroid / "build" / "org.example.app" / ANDROID


def files(folder):
    return {str(p.relative_to(folder)): p.read_text() for p in folder.rglob("*") if p.is_file()}


def test_only_known_files_of_the_wanted_locales_are_copied(hub, settings, folder):
    wanted = {
        "en-US/title.txt": "Name",
        "en-US/short_description.txt": "Short",
        "en-US/full_description.txt": "Full",
        "en-US/images/icon.png": "icon",
        "en-US/images/phoneScreenshots/1.png": "screenshot",
        "en-US/changelogs/7.txt": "News",
        "es/short_description.txt": "Corto",
    }
    others = {
        "en-US/changelogs/6.txt": "Old news",
        "en-US/images/tenInchScreenshots/1.png": "tablet",
        "en-US/script.sh": "code",
        "de/short_description.txt": "Kurz",
    }
    hub.tree("v1", {f"{ANDROID}/{name}": text for name, text in (wanted | others).items()})
    settings = replace(settings, locales=("en-US", "es"))
    assert fetch_information(APP, "v1", APK, settings) is True
    assert files(folder) == wanted


@pytest.mark.parametrize("prefix", ["app/fastlane/metadata/android", "metadata"])
def test_other_usual_places(hub, settings, folder, prefix):
    hub.tree("v1", {f"{prefix}/en-US/short_description.txt": "Short"})
    fetch_information(APP, "v1", APK, settings)
    assert files(folder) == {"en-US/short_description.txt": "Short"}


def test_the_closest_folder_to_the_root_wins(hub, settings, folder):
    name = "en-US/short_description.txt"
    hub.tree("v1", {f"a/lib/{ANDROID}/{name}": "Library", f"{ANDROID}/{name}": "App"})
    fetch_information(APP, "v1", APK, settings)
    assert files(folder) == {name: "App"}


def test_without_a_summary_the_repository_description_is_used(hub, settings, folder):
    hub.tree("v1", {f"{ANDROID}/en-US/images/icon.png": "icon"})
    hub.repository("What it does")
    fetch_information(APP, "v1", APK, settings)
    assert files(folder)["en-US/short_description.txt"] == "What it does"


def test_repository_without_description(hub, settings, folder):
    hub.tree("v1", {})
    hub.repository(None)
    fetch_information(APP, "v1", APK, settings)
    assert files(folder) == {}


def test_new_release_replaces_the_previous_files(hub, settings, folder):
    summary = f"{ANDROID}/en-US/short_description.txt"
    hub.tree("v1", {summary: "One", f"{ANDROID}/en-US/images/icon.png": "icon"})
    hub.tree("v2", {summary: "Two"})
    fetch_information(APP, "v1", APK, settings)
    assert fetch_information(APP, "v2", APK, settings) is True
    assert files(folder) == {"en-US/short_description.txt": "Two"}


def test_same_release_is_requested_again_only_for_other_locales(hub, settings):
    hub.tree("v1", {f"{ANDROID}/en-US/short_description.txt": "Short"})
    fetch_information(APP, "v1", APK, settings)
    hub.repository("What it does")
    before = len(hub.requests)
    assert fetch_information(APP, "v1", APK, settings) is False
    assert len(hub.requests) == before
    assert fetch_information(APP, "v1", APK, replace(settings, locales=("es",))) is True


def test_failure_keeps_the_previous_files_and_is_retried(hub, settings, folder):
    summary = f"{ANDROID}/en-US/short_description.txt"
    hub.tree("v1", {summary: "One"})
    hub.tree("v2", {summary: "Two"})
    fetch_information(APP, "v1", APK, settings)
    hub.cut = True
    with pytest.raises(DownloadError):
        fetch_information(APP, "v2", APK, settings)
    assert files(folder) == {"en-US/short_description.txt": "One"}
    hub.cut = False
    assert fetch_information(APP, "v2", APK, settings) is True


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("SourceCode: ''", "SourceCode: https://github.com/a/b"),
        ("SourceCode: https://example.org", "SourceCode: https://example.org"),
    ],
)
def test_source_code_is_filled_only_when_empty(hub, settings, before, after):
    hub.tree("v1", {f"{ANDROID}/en-US/short_description.txt": "Short"})
    settings.metadata.mkdir()
    path = settings.metadata / "org.example.app.yml"
    path.write_text(f"Name: By hand\n{before}\nSummary: ''\n")
    fetch_information(APP, "v1", APK, settings)
    assert path.read_text() == f"Name: By hand\n{after}\nSummary: ''\n"


def test_private_repository(hub, settings, folder):
    hub.tree("v1", {f"{ANDROID}/en-US/short_description.txt": "Short"})
    hub.private = True
    fetch_information(APP, "v1", APK, replace(settings, github_token="t0ken"))
    assert files(folder) == {"en-US/short_description.txt": "Short"}
    accepted = {headers["Accept"] for url, headers in hub.requests if "/contents/" in url}
    assert accepted == {"application/vnd.github.raw+json"}


def test_information_of_another_repository(hub, settings, folder):
    app = App("app", "a/b", info="up/stream")
    summary = f"{ANDROID}/en-US/short_description.txt"
    hub.tree("v1", {summary: "Builder"})
    hub.tree("HEAD", {summary: "Original"}, repo="up/stream")
    settings.metadata.mkdir()
    path = settings.metadata / "org.example.app.yml"
    path.write_text("SourceCode: ''\n")
    assert fetch_information(app, "v1", APK, settings) is True
    assert files(folder) == {"en-US/short_description.txt": "Original"}
    assert path.read_text() == "SourceCode: https://github.com/up/stream\n"


def test_information_of_another_repository_is_refreshed_with_each_release(hub, settings, folder):
    app = App("app", "a/b", info="up/stream")
    summary = f"{ANDROID}/en-US/short_description.txt"
    hub.tree("HEAD", {summary: "One"}, repo="up/stream")
    fetch_information(app, "v1", APK, settings)
    hub.tree("HEAD", {summary: "Two"}, repo="up/stream")
    assert fetch_information(app, "v1", APK, settings) is False
    assert fetch_information(app, "v2", APK, settings) is True
    assert files(folder) == {"en-US/short_description.txt": "Two"}
