import os

import pytest
import yaml

from fdroid_shelf.settings import ConfigError
from fdroid_shelf.signing import prepare


def add_key(settings):
    settings.fdroid.mkdir(parents=True)
    settings.keystore.write_bytes(b"existing key")


def test_first_start_creates_key_and_config(settings, fake_run):
    prepare(settings)
    assert fake_run.calls[0][:2] == ["keytool", "-genkeypair"]
    assert settings.keystore.stat().st_mode & 0o777 == 0o600
    config = yaml.safe_load((settings.fdroid / "config.yml").read_text())
    assert config["keystorepass"] == {"env": "KEYSTORE_PASS"}
    assert config["repo_url"] == settings.repo_url and config["archive_older"] == 0
    assert (settings.fdroid / "config.yml").stat().st_mode & 0o777 == 0o600


def test_folders_are_created(settings, fake_run):
    prepare(settings)
    assert settings.drop.is_dir() and settings.repo.is_dir()


def test_existing_key_is_kept(settings, fake_run):
    add_key(settings)
    prepare(settings)
    assert not fake_run.named("-genkeypair")
    assert settings.keystore.read_bytes() == b"existing key"


def test_missing_key_with_an_index_stops(settings, fake_run):
    settings.repo.mkdir(parents=True)
    (settings.repo / "entry.jar").touch()
    with pytest.raises(ConfigError, match=r"keystore\.p12"):
        prepare(settings)
    assert not fake_run.named("-genkeypair")


def test_wrong_password_is_reported(settings, fake_run):
    add_key(settings)
    fake_run.fail("-list")
    with pytest.raises(ConfigError, match="KEYSTORE_PASS"):
        prepare(settings)


def test_wrong_alias_is_reported(settings, fake_run):
    add_key(settings)
    fake_run.fail("-list", "-alias")
    with pytest.raises(ConfigError, match="KEY_ALIAS"):
        prepare(settings)


def test_failed_key_creation_shows_the_reason(settings, fake_run):
    fake_run.fail("-genkeypair", output="keytool error: no space")
    with pytest.raises(ConfigError, match="no space"):
        prepare(settings)


@pytest.mark.skipif(os.getuid() == 0, reason="root can write anywhere")
@pytest.mark.parametrize("folder", ["data", "drop", "fdroid", "repo"])
def test_unwritable_folder_names_folder_and_user(settings, fake_run, folder):
    path = getattr(settings, folder)
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o500)
    try:
        with pytest.raises(ConfigError) as error:
            prepare(settings)
    finally:
        path.chmod(0o700)
    assert str(path) in str(error.value) and str(os.getuid()) in str(error.value)


@pytest.mark.skipif(os.getuid() == 0, reason="root can read anything")
def test_unreadable_key_does_not_blame_the_password(settings, fake_run):
    add_key(settings)
    settings.keystore.chmod(0)
    fake_run.fail("-list")
    with pytest.raises(ConfigError, match=rf"keystore\.p12 .*{os.getuid()}") as error:
        prepare(settings)
    assert "KEYSTORE_PASS" not in str(error.value)


@pytest.mark.skipif(os.getuid() == 0, reason="root can write anywhere")
def test_unwritable_metadata_is_explained(settings, fake_run):
    settings.metadata.mkdir(parents=True)
    settings.metadata.chmod(0o500)
    try:
        with pytest.raises(ConfigError, match="metadata is not writable"):
            prepare(settings)
    finally:
        settings.metadata.chmod(0o700)


def test_unwritable_configuration_is_explained(settings, fake_run):
    (settings.fdroid / "config.yml").mkdir(parents=True)
    with pytest.raises(ConfigError, match=r"config\.yml"):
        prepare(settings)
