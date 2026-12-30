import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

UNITS = {"m": 60, "h": 3600, "d": 86400}
MIN_PASSWORD_LENGTH = 6  # enforced by keytool


class ConfigError(Exception):
    """A mistake in the configuration, shown to the user as one line."""


@dataclass(frozen=True)
class Settings:
    repo_url: str
    repo_name: str
    repo_description: str
    key_alias: str
    interval: int
    locales: tuple[str, ...]
    github_token: str | None
    data: Path
    apps_file: Path

    @property
    def drop(self) -> Path:
        return self.data / "apks"

    @property
    def fdroid(self) -> Path:
        return self.data / "fdroid"

    @property
    def repo(self) -> Path:
        return self.fdroid / "repo"

    @property
    def metadata(self) -> Path:
        return self.fdroid / "metadata"

    @property
    def staging(self) -> Path:
        return self.fdroid / "staging"

    @property
    def suspects(self) -> Path:
        return self.fdroid / "suspects"

    @property
    def rejected(self) -> Path:
        return self.fdroid / "rejected"

    @property
    def keystore(self) -> Path:
        return self.fdroid / "keystore.p12"


def load_settings(env: Mapping[str, str]) -> Settings:
    repo_url = env.get("REPO_URL", "").rstrip("/")
    if not re.fullmatch(r"https?://[^/]+(/.*)?/fdroid/repo", repo_url):
        raise ConfigError("REPO_URL must be a full address that ends in /fdroid/repo")
    if len(env.get("KEYSTORE_PASS", "")) < MIN_PASSWORD_LENGTH:
        raise ConfigError(f"KEYSTORE_PASS must have at least {MIN_PASSWORD_LENGTH} characters")
    return Settings(
        repo_url=repo_url,
        repo_name=env.get("REPO_NAME") or "F-Droid repository",
        repo_description=env.get("REPO_DESCRIPTION") or "Self-hosted Android apps",
        key_alias=env.get("KEY_ALIAS") or "fdroid",
        interval=_seconds(env.get("UPDATE_INTERVAL") or "6h"),
        locales=_locales(env.get("LOCALES") or "en-US"),
        github_token=env.get("FDROID_GITHUB_TOKEN") or None,
        data=Path(env.get("DATA_DIR") or "/data"),
        apps_file=Path(env.get("APPS_FILE") or "/config/apps.yaml"),
    )


def _locales(value: str) -> tuple[str, ...]:
    locales = tuple(value.replace(",", " ").split())
    if not locales or not all(
        re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]+)*", name) for name in locales
    ):
        raise ConfigError("LOCALES must be a list of languages, such as en-US,es")
    return locales


def _seconds(value: str) -> int:
    match = re.fullmatch(r"([1-9]\d*)([mhd])", value)
    if not match:
        raise ConfigError("UPDATE_INTERVAL must be a number and a unit, such as 30m, 6h or 1d")
    return int(match[1]) * UNITS[match[2]]
