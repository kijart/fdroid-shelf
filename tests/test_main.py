import os
import signal
import subprocess
import sys
import time

import pytest

from fdroid_shelf import __main__ as cli
from fdroid_shelf.repository import IndexingError


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("REPO_URL", "https://apps.example.org/fdroid/repo")
    monkeypatch.setenv("KEYSTORE_PASS", "secret123")
    monkeypatch.setenv("UPDATE_INTERVAL", "1h")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "LAST_RUN", tmp_path / "last-run")


@pytest.mark.parametrize(("result", "code"), [(True, 0), (False, 1)])
def test_update_command_exit_code(monkeypatch, result, code):
    monkeypatch.setattr(cli, "update", lambda settings: result)
    assert cli.main(["update"]) == code
    assert cli.LAST_RUN.exists()


@pytest.mark.parametrize("error", [IndexingError("bad index"), OSError("disk full")])
def test_failed_index_is_logged_and_not_counted_as_a_run(monkeypatch, caplog, error):
    def fail(settings):
        raise error

    monkeypatch.setattr(cli, "update", fail)
    assert cli.main(["update"]) == 1
    assert str(error) in caplog.text
    assert not cli.LAST_RUN.exists()


def test_healthcheck():
    assert cli.main(["healthcheck"]) == 1
    cli.LAST_RUN.touch()
    assert cli.main(["healthcheck"]) == 0
    old = time.time() - (2 * 3600 + 601)
    os.utime(cli.LAST_RUN, (old, old))
    assert cli.main(["healthcheck"]) == 1


def test_config_error_is_one_line(monkeypatch, capsys):
    monkeypatch.setenv("REPO_URL", "")
    assert cli.main(["run"]) == 1
    error = capsys.readouterr().err
    assert "REPO_URL" in error and "Traceback" not in error and error.count("\n") == 1


def test_run_goes_on_after_a_failed_update_until_sigterm(tmp_path):
    script = (
        "from fdroid_shelf import __main__ as cli\n"
        "cli.prepare = lambda settings: None\n"
        "def fail(settings): raise cli.IndexingError('bad index')\n"
        "cli.update = fail\n"
        "raise SystemExit(cli.main(['run']))\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        assert "bad index" in process.stdout.readline()
        assert process.poll() is None
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
    finally:
        process.kill()
        process.stdout.close()
