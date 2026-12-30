import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from fdroid_shelf.settings import ConfigError

RESERVED_NAMES = {"manual"}  # prefix of the APKs added by hand


@dataclass(frozen=True)
class App:
    name: str
    github: str
    apk: str | None = None
    version: str | None = None
    info: str | None = None


def load_apps(path: Path) -> list[App]:
    try:
        content = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ConfigError(f"{path} cannot be read: {error}") from error
    if content is None:
        return []
    if not isinstance(content, dict) or set(content) != {"apps"}:
        raise ConfigError(f"{path} must have a single section called apps")
    entries = content["apps"] or {}
    if not isinstance(entries, dict):
        raise ConfigError(f"{path}: apps must be a list of names, each with its options")
    return [_app(name, options) for name, options in entries.items()]


def _app(name: object, options: object) -> App:
    def invalid(reason: str) -> ConfigError:
        return ConfigError(f"app {name}: {reason}")

    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]+", name) or name in RESERVED_NAMES:
        raise invalid("the name must have only a-z, 0-9 and hyphens, and cannot be manual")
    if not isinstance(options, dict) or "github" not in options:
        raise invalid("github is missing")
    if unknown := set(options) - {"github", "apk", "version", "info"}:
        raise invalid(f"unknown option {', '.join(map(str, sorted(unknown, key=str)))}")
    for key, value in options.items():
        if not isinstance(value, str):
            raise invalid(f"{key} must be text, in quotes if it is a number")
    for key in ("github", "info"):
        if key in options and not re.fullmatch(r"[\w.-]+/[\w.-]+", options[key]):
            raise invalid(f"{key} must be owner/repository")
    try:
        re.compile(options.get("apk", ""))
    except re.error as error:
        raise invalid(f"apk is not a valid regular expression: {error}") from error
    return App(name=name, **options)
