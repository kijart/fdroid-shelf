import fcntl
import json
import threading

import pytest

from fdroid_shelf.github import DownloadError
from fdroid_shelf.signing import prepare
from fdroid_shelf.update import update


@pytest.fixture(autouse=True)
def ready(settings, fake_run):
    prepare(settings)


def write_index(settings, *codes):
    versions = {}
    for code in codes:
        (settings.repo / f"app_{code}.apk").touch()
        versions[str(code)] = {
            "file": {"name": f"/app_{code}.apk"},
            "manifest": {"versionCode": code, "signer": {"sha256": ["ab" * 32]}},
        }
    index = {"packages": {"org.example.app": {"versions": versions}}}
    (settings.repo / "index-v2.json").write_text(json.dumps(index))


def test_update_indexes_again_only_after_cleaning(settings, fake_run):
    write_index(settings, 1, 2, 3)
    assert update(settings) is True
    assert len(fake_run.named("--create-metadata")) == 1
    write_index(settings, 1, 2, 3, 4)
    assert update(settings) is True
    assert len(fake_run.named("--create-metadata")) == 3


def test_problem_with_one_apk_still_builds_the_index(settings, fake_run):
    write_index(settings, 1)
    (settings.drop / "broken.apk").touch()
    fake_run.fail("verify")
    assert update(settings) is False
    assert len(fake_run.named("--create-metadata")) == 1


def test_second_update_waits_for_the_lock(settings, fake_run):
    write_index(settings, 1)
    with (settings.fdroid / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        second = threading.Thread(target=update, args=(settings,))
        second.start()
        second.join(0.2)
        assert second.is_alive() and not fake_run.named("--create-metadata")
    second.join(5)
    assert not second.is_alive() and fake_run.named("--create-metadata")


def write_apps(settings, text):
    settings.apps_file.parent.mkdir(exist_ok=True)
    settings.apps_file.write_text(text)


def test_one_failing_app_does_not_stop_the_rest(settings, fake_run, monkeypatch, caplog):
    write_index(settings, 1)
    write_apps(settings, "apps: {bad: {github: a/bad}, good: {github: a/good}}")
    (settings.drop / "manual.apk").write_bytes(b"manual")
    fetched = []

    def fetch(app, settings):
        if app.name == "bad":
            raise DownloadError("no release")
        fetched.append(app.name)

    monkeypatch.setattr("fdroid_shelf.update.fetch", fetch)
    assert update(settings) is False
    assert fetched == ["good"]
    assert "bad: no release" in caplog.text
    assert list(settings.repo.glob("manual_*")) and fake_run.named("--create-metadata")


def test_invalid_apps_file_still_publishes_manual_apks(settings, fake_run, caplog):
    write_index(settings, 1)
    write_apps(settings, "apps: [")
    (settings.drop / "manual.apk").write_bytes(b"manual")
    assert update(settings) is False
    [problem] = [record for record in caplog.records if "apps.yaml" in record.message]
    assert "\n" not in problem.message
    assert list(settings.repo.glob("manual_*")) and fake_run.named("--create-metadata")
