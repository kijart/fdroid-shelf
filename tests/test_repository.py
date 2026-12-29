import json

import pytest

from fdroid_shelf.repository import IndexingError, Published, build_index, clean, collect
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
