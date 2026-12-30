import json

import pytest
import yaml

from fdroid_shelf.apps import App
from fdroid_shelf.repository import (
    IndexingError,
    Published,
    build_index,
    clean,
    collect,
    pin_signers,
    reject,
)
from fdroid_shelf.signing import prepare


@pytest.fixture(autouse=True)
def ready(settings, fake_run):
    prepare(settings)


def drop(settings, name, content=b"apk"):
    (settings.drop / name).write_bytes(content)


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_same_name_different_content_keeps_both(settings):
    drop(settings, "app-release.apk", b"one")
    assert collect(settings) == []
    drop(settings, "app-release.apk", b"two")
    assert collect(settings) == []
    assert len(list(settings.repo.glob("manual_app-release_*.apk"))) == 2
    assert names(settings.drop) == []


def test_same_content_with_another_name_is_not_added_twice(settings):
    drop(settings, "app.apk", b"one")
    drop(settings, "copy of app.apk", b"one")
    assert collect(settings) == []
    assert len(names(settings.repo)) == 1
    assert names(settings.drop) == []


def test_invalid_apk_stays_in_the_drop_folder(settings, fake_run):
    drop(settings, "broken.apk")
    drop(settings, "good.apk", b"good")
    fake_run.fail("verify", str(settings.drop / "broken.apk"))
    problems = collect(settings)
    assert len(problems) == 1 and "broken.apk" in problems[0]
    assert names(settings.drop) == ["broken.apk"]
    assert len(names(settings.repo)) == 1


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("-My app (1).APK", "manual_My-app-1_"),
        ("ES-DE_3.4.0.apk", "manual_ES-DE-3.4.0_"),
        ("アプリ.apk", "manual_app_"),
    ],
)
def test_names_are_made_safe(settings, name, expected):
    drop(settings, name)
    collect(settings)
    [published] = names(settings.repo)
    assert published == f"{expected}dd37c2d7.apk"


def test_other_files_are_ignored(settings):
    for name in (".DS_Store", "._app.apk", "notes.txt"):
        drop(settings, name)
    (settings.drop / "folder.apk").mkdir()
    assert collect(settings) == []
    assert len(names(settings.drop)) == 4
    assert names(settings.repo) == []


def published(*codes, package="org.example.app"):
    return [Published(package, code, "ab" * 32, f"{package}_{code}.apk") for code in codes]


def test_clean_keeps_the_newest_three_by_version_code(settings):
    apps = published(9, 12, 10, 11) + published(1, package="org.example.other")
    for app in apps:
        (settings.repo / app.file).touch()
    assert clean(settings, apps) is True
    assert names(settings.repo) == [
        "org.example.app_10.apk",
        "org.example.app_11.apk",
        "org.example.app_12.apk",
        "org.example.other_1.apk",
    ]


def test_clean_without_old_versions_does_nothing(settings):
    assert clean(settings, published(1, 2, 3)) is False


def test_index_is_read(settings):
    index = {
        "packages": {
            "org.example.app": {
                "versions": {
                    "0f": {
                        "file": {"name": "/app.apk"},
                        "manifest": {"versionCode": 7, "signer": {"sha256": ["cd" * 32]}},
                    }
                }
            }
        }
    }
    (settings.repo / "index-v2.json").write_text(json.dumps(index))
    assert build_index(settings) == [Published("org.example.app", 7, "cd" * 32, "app.apk")]


def test_failed_index_raises_with_the_output(settings, fake_run):
    fake_run.fail("fdroid", output="ERROR: bad thing")
    with pytest.raises(IndexingError, match="bad thing"):
        build_index(settings)


def test_pinned_app_keeps_only_that_version(settings):
    package = "org.example.foo"
    files = {
        "foo_v1.apk": (package, 1),
        "foo_v2.apk": (package, 2),
        "foo-bar_v1.apk": ("org.example.bar", 1),
        "manual_foo_12345678.apk": (package, 3),
    }
    apks = [Published(name, code, "ab" * 32, file) for file, (name, code) in files.items()]
    for file in files:
        (settings.repo / file).touch()
    apps = [App("foo", "a/b", version="v1"), App("foo-bar", "a/c")]
    assert clean(settings, apks, apps) is True
    assert names(settings.repo) == ["foo-bar_v1.apk", "foo_v1.apk", "manual_foo_12345678.apk"]


def test_pinned_app_keeps_the_others_until_it_is_published(settings):
    (settings.repo / "foo_v2.apk").touch()
    apks = [Published("org.example.foo", 2, "ab" * 32, "foo_v2.apk")]
    assert clean(settings, apks, [App("foo", "a/b", version="v1")]) is False


def test_pinned_version_is_kept_even_when_it_is_the_oldest(settings):
    package = "org.example.foo"
    apks = [Published(package, 1, "ab" * 32, "foo_v1.apk")]
    apks += [Published(package, code, "ab" * 32, f"manual_{code}.apk") for code in (2, 3, 4)]
    for apk in apks:
        (settings.repo / apk.file).touch()
    assert clean(settings, apks, [App("foo", "a/b", version="v1")]) is False


def test_index_missing_after_success_is_an_error(settings):
    with pytest.raises(IndexingError, match=r"index-v2\.json"):
        build_index(settings)


def metadata(settings, text):
    settings.metadata.mkdir(exist_ok=True)
    path = settings.metadata / "org.example.app.yml"
    path.write_text(text)
    return path


def test_first_signer_is_pinned_once(settings):
    path = metadata(settings, "Name: Example")
    assert pin_signers(settings, published(1)) is True
    assert yaml.safe_load(path.read_text()) == {
        "Name": "Example",
        "AllowedAPKSigningKeys": "ab" * 32,
    }
    assert pin_signers(settings, published(1)) is False


def test_existing_pin_and_comments_are_untouched(settings):
    text = f"# by hand\nAllowedAPKSigningKeys: {'cd' * 32}\n"
    path = metadata(settings, text)
    assert pin_signers(settings, published(1)) is False
    assert path.read_text() == text


def test_apk_missing_from_the_index_is_moved(settings):
    [known] = published(1)
    (settings.repo / known.file).touch()
    (settings.repo / "strange.apk").touch()
    [problem] = reject(settings, [known])
    assert "strange.apk" in problem and "signature or format" in problem
    assert names(settings.repo) == [known.file]
    assert names(settings.rejected) == ["strange.apk"]
    assert reject(settings, [known]) == []
