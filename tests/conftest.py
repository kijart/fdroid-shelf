import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from fdroid_shelf import commands
from fdroid_shelf.settings import Settings, load_settings


class FakeRun:
    """Stands in for the external commands: records them and fails those told to fail."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.failures: list[tuple[set[str], str]] = []
        self.actions: dict[str, Callable[[], None]] = {}

    def fail(self, *words: str, output: str = "") -> None:
        self.failures.append((set(words), output))

    def on(self, word: str, action: Callable[[], None]) -> None:
        self.actions[word] = action

    def __call__(self, args, cwd=None):
        self.calls.append(args)
        for words, output in self.failures:
            if words <= set(args):
                return subprocess.CompletedProcess(args, 1, "", output)
        if "-genkeypair" in args:
            Path(args[args.index("-keystore") + 1]).write_bytes(b"key")
        for word, action in self.actions.items():
            if word in args:
                action()
        return subprocess.CompletedProcess(args, 0, "", "")

    def named(self, word: str) -> list[list[str]]:
        return [call for call in self.calls if word in call]


@pytest.fixture
def fake_run(monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(commands, "run", fake)
    return fake


@pytest.fixture
def settings(tmp_path) -> Settings:
    data = tmp_path / "data"
    data.mkdir()
    return load_settings(
        {
            "REPO_URL": "https://apps.example.org/fdroid/repo",
            "KEYSTORE_PASS": "secret123",
            "DATA_DIR": str(data),
            "APPS_FILE": str(tmp_path / "config" / "apps.yaml"),
        }
    )
