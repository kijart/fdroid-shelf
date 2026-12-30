from pathlib import Path

import pytest

from fdroid_shelf.settings import ConfigError, load_settings

BASE = {"REPO_URL": "https://apps.example.org/fdroid/repo", "KEYSTORE_PASS": "secret123"}


def test_defaults():
    s = load_settings(BASE)
    assert (s.interval, s.key_alias, s.github_token) == (21600, "fdroid", None)
    assert s.repo == Path("/data/fdroid/repo")


def test_empty_optional_values_use_the_defaults():
    s = load_settings(BASE | {"UPDATE_INTERVAL": "", "KEY_ALIAS": "", "FDROID_GITHUB_TOKEN": ""})
    assert (s.interval, s.key_alias, s.github_token) == (21600, "fdroid", None)


def test_interval_in_minutes():
    assert load_settings(BASE | {"UPDATE_INTERVAL": "30m"}).interval == 1800


def test_final_slash_of_the_url_is_removed():
    s = load_settings(BASE | {"REPO_URL": BASE["REPO_URL"] + "/"})
    assert s.repo_url == "https://apps.example.org/fdroid/repo"


@pytest.mark.parametrize(
    "change",
    [
        {"REPO_URL": ""},
        {"REPO_URL": "https://apps.example.org"},
        {"REPO_URL": "apps.example.org/fdroid/repo"},
        {"KEYSTORE_PASS": ""},
        {"KEYSTORE_PASS": "short"},
        {"UPDATE_INTERVAL": "often"},
        {"UPDATE_INTERVAL": "0h"},
    ],
)
def test_invalid_values_name_the_variable(change):
    with pytest.raises(ConfigError, match=next(iter(change))):
        load_settings(BASE | change)


def test_the_password_is_not_in_the_error():
    with pytest.raises(ConfigError) as error:
        load_settings(BASE | {"KEYSTORE_PASS": "abc12"})
    assert "abc12" not in str(error.value)


def test_locales():
    assert load_settings(BASE).locales == ("en-US",)
    assert load_settings(BASE | {"LOCALES": "en-US, es"}).locales == ("en-US", "es")
    with pytest.raises(ConfigError, match="LOCALES"):
        load_settings(BASE | {"LOCALES": "../etc"})


def test_token_of_the_terminal_is_not_used():
    assert load_settings(BASE | {"GITHUB_TOKEN": "other"}).github_token is None
    assert load_settings(BASE | {"FDROID_GITHUB_TOKEN": "mine"}).github_token == "mine"
