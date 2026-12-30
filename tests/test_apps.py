import pytest
import yaml

from fdroid_shelf.apps import App, load_apps
from fdroid_shelf.settings import ConfigError


def write(tmp_path, apps):
    path = tmp_path / "apps.yaml"
    path.write_text(yaml.safe_dump({"apps": apps}, sort_keys=False))
    return path


def test_apps_are_read(tmp_path):
    path = write(
        tmp_path,
        {
            "newpipe": {"github": "TeamNewPipe/NewPipe", "apk": r"NewPipe_v[\d.]+\.apk"},
            "vaca": {"github": "msp1974/ViewAssist_Companion_App", "version": "v0.14.2"},
            "infinity": {"github": "me/builder", "info": "Docile-Alligator/Infinity-For-Reddit"},
        },
    )
    assert load_apps(path) == [
        App("newpipe", "TeamNewPipe/NewPipe", apk=r"NewPipe_v[\d.]+\.apk"),
        App("vaca", "msp1974/ViewAssist_Companion_App", version="v0.14.2"),
        App("infinity", "me/builder", info="Docile-Alligator/Infinity-For-Reddit"),
    ]


@pytest.mark.parametrize("content", [None, "", "# nothing yet\n", "apps:\n"])
def test_missing_or_empty_file_is_an_empty_list(tmp_path, content):
    path = tmp_path / "apps.yaml"
    if content is not None:
        path.write_text(content)
    assert load_apps(path) == []


@pytest.mark.parametrize(
    "entry",
    [
        {"My_App": {"github": "a/b"}},
        {"manual": {"github": "a/b"}},
        {"app": {}},
        {"app": None},
        {"app": {"github": "https://github.com/a/b"}},
        {"app": {"github": "a/b", "apk": "("}},
        {"app": {"github": "a/b", "info": "https://github.com/c/d"}},
        {"app": {"github": "a/b", "verison": "1"}},
        {"app": {"github": "a/b", "version": 1.4}},
    ],
)
def test_invalid_entries_name_the_app(entry, tmp_path):
    with pytest.raises(ConfigError, match=next(iter(entry))):
        load_apps(write(tmp_path, entry))


@pytest.mark.parametrize("content", ["apps: [", "- one\n", "apps: text\n", "other: {}\n"])
def test_invalid_file_is_reported(tmp_path, content):
    path = tmp_path / "apps.yaml"
    path.write_text(content)
    with pytest.raises(ConfigError, match=r"apps\.yaml"):
        load_apps(path)
