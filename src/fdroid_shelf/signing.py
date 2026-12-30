import os
from pathlib import Path

import yaml

from fdroid_shelf import commands
from fdroid_shelf.settings import ConfigError, Settings

STOREPASS = ["-storepass:env", "KEYSTORE_PASS"]


def prepare(settings: Settings) -> None:
    """Leave the folders, the signing key and the configuration of fdroidserver ready."""
    for folder in (settings.drop, settings.fdroid, settings.repo):
        _ensure_writable(folder)
    if settings.metadata.exists():
        _ensure_writable(settings.metadata)
    if settings.keystore.exists():
        _check_key(settings)
    elif (settings.repo / "entry.jar").exists():
        raise ConfigError(
            f"{settings.keystore} is missing but a signed index exists: restore the key from its "
            "backup, because devices would not accept a new one"
        )
    else:
        _create_key(settings)
    _write_config(settings)


def _ensure_writable(folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        writable = os.access(folder, os.W_OK | os.X_OK)
    except OSError:
        writable = False
    if not writable:
        raise ConfigError(f"{folder} is not writable by user {os.getuid()}:{os.getgid()}")


def _create_key(settings: Settings) -> None:
    result = commands.run(
        [
            "keytool",
            "-genkeypair",
            "-keystore",
            str(settings.keystore),
            "-storetype",
            "PKCS12",
            *STOREPASS,
            "-alias",
            settings.key_alias,
            "-dname",
            f"CN={settings.key_alias}",
            "-keyalg",
            "RSA",
            "-keysize",
            "4096",
            "-validity",
            "10950",
        ]
    )
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()
        raise ConfigError(f"the signing key could not be created: {output}")
    settings.keystore.chmod(0o600)


def _check_key(settings: Settings) -> None:
    if not os.access(settings.keystore, os.R_OK):
        raise ConfigError(f"{settings.keystore} cannot be read by user {os.getuid()}:{os.getgid()}")
    show = ["keytool", "-list", "-keystore", str(settings.keystore), *STOREPASS]
    if commands.run(show).returncode != 0:
        raise ConfigError(f"{settings.keystore} cannot be opened with KEYSTORE_PASS")
    if commands.run([*show, "-alias", settings.key_alias]).returncode != 0:
        raise ConfigError(
            f"{settings.keystore} has no key called {settings.key_alias}: set KEY_ALIAS"
        )


def _write_config(settings: Settings) -> None:
    password = {"env": "KEYSTORE_PASS"}
    config = {
        "repo_url": settings.repo_url,
        "repo_name": settings.repo_name,
        "repo_description": settings.repo_description,
        "archive_older": 0,
        "keystore": settings.keystore.name,
        "repo_keyalias": settings.key_alias,
        "keystorepass": password,
        "keypass": password,
    }
    path = settings.fdroid / "config.yml"
    try:
        path.touch(mode=0o600)
        path.chmod(0o600)
        path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{path} cannot be written: {error}") from error
