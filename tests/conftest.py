import hashlib
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
import requests

from fdroid_shelf import commands
from fdroid_shelf.settings import Settings, load_settings
from fdroid_shelf.signing import prepare


class FakeRun:
    """Stands in for the external commands: records them and fails those told to fail."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.failures: list[tuple[set[str], str]] = []
        self.actions: dict[str, Callable[[], str | None]] = {}

    def fail(self, *words: str, output: str = "") -> None:
        self.failures.append((set(words), output))

    def on(self, word: str, action: Callable[[], str | None]) -> None:
        self.actions[word] = action

    def __call__(self, args, cwd=None):
        self.calls.append(args)
        for words, output in self.failures:
            if words <= set(args):
                return subprocess.CompletedProcess(args, 1, "", output)
        if "-genkeypair" in args:
            Path(args[args.index("-keystore") + 1]).write_bytes(b"key")
        for word, action in self.actions.items():
            if word in args and (error := action()):
                return subprocess.CompletedProcess(args, 1, "", error)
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


class FakeGitHub:
    """Answers the requests of the program with the data of the test."""

    def __init__(self):
        self.requests = []
        self.answers = {}
        self.files = {}
        self.status = 200
        self.headers = {}
        self.cut = False
        self.private = False

    def release(self, tag, *names, repo="a/b", digest=True, latest=True, content=None):
        assets = []
        for name in names:
            url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
            data = content or f"{tag} {name}".encode()
            api = f"https://api.github.com/repos/{repo}/releases/assets/{len(self.files)}"
            self.files[url] = self.files[api] = data
            assets.append(
                {
                    "name": name,
                    "url": api,
                    "browser_download_url": url,
                    "size": len(data),
                    "digest": f"sha256:{hashlib.sha256(data).hexdigest()}" if digest else None,
                }
            )
        body = {"tag_name": tag, "assets": assets}
        base = f"https://api.github.com/repos/{repo}/releases"
        self.answers[f"{base}/tags/{tag}"] = body
        if latest:
            self.answers[f"{base}/latest"] = body

    def tree(self, tag, files, repo="a/b"):
        entries = []
        for path, text in files.items():
            raw = f"https://raw.githubusercontent.com/{repo}/{tag}/{path}"
            api = f"https://api.github.com/repos/{repo}/contents/{path}?ref={tag}"
            self.files[raw] = self.files[api] = text.encode()
            entries.append({"path": path, "mode": "100644", "type": "blob", "size": len(text)})
        url = f"https://api.github.com/repos/{repo}/git/trees/{tag}?recursive=1"
        self.answers[url] = {"sha": "0" * 40, "tree": entries, "truncated": False}

    def repository(self, description, repo="a/b"):
        self.answers[f"https://api.github.com/repos/{repo}"] = {"description": description}

    def get(self, url, headers=None, timeout=None, stream=False):
        assert timeout
        self.requests.append((url, headers or {}))
        response = requests.Response()
        response.url = url
        response.status_code = self.status
        response.headers.update(self.headers)
        allowed = url.startswith("https://api.github.com/") and "Authorization" in (headers or {})
        if self.private and not allowed:
            response.status_code = 404
        elif url in self.answers:
            body = self.answers[url]
            response.json = lambda: body
        elif url in self.files:
            response.iter_content = lambda size: self._chunks(self.files[url])
        elif self.status == 200:
            response.status_code = 404
        response.raw = response._content = b""
        return response

    def _chunks(self, content):
        yield content[:5]
        if self.cut:
            raise requests.ConnectionError("connection lost")
        yield content[5:]

    def downloads(self):
        return [url for url, _ in self.requests if "/download/" in url]


@pytest.fixture
def hub(monkeypatch, settings, fake_run):
    prepare(settings)
    fake = FakeGitHub()
    monkeypatch.setattr(requests, "get", fake.get)
    return fake
