import fcntl
import json
import threading

import pytest
import yaml

from fdroid_shelf.github import DownloadError, Release
from fdroid_shelf.repository import IndexingError
from fdroid_shelf.signing import prepare
from fdroid_shelf.update import update

SIGNER, OTHER = "ab" * 32, "cd" * 32


@pytest.fixture(autouse=True)
def fdroid(settings, fake_run):
    """Makes the fake `fdroid update` index the APKs of the tests, which are small JSON files."""

    def index_repo():
        packages = {}
        for path in sorted(settings.repo.glob("*.apk")):
            apk = json.loads(path.read_text())
            if not apk["code"]:
                return "AttributeError: 'NoneType' object has no attribute 'startswith'"
            metadata = settings.metadata / f"{apk['package']}.yml"
            metadata.parent.mkdir(exist_ok=True)
            if not metadata.exists():
                metadata.write_text("Name: Example\nSourceCode: ''\n")
            allowed = yaml.safe_load(metadata.read_text()).get("AllowedAPKSigningKeys")
            if allowed and apk["signer"] != allowed:
                continue
            packages.setdefault(apk["package"], {"versions": {}})["versions"][path.name] = {
                "file": {"name": f"/{path.name}"},
                "manifest": {"versionCode": apk["code"], "signer": {"sha256": [apk["signer"]]}},
            }
        (settings.repo / "index-v2.json").write_text(json.dumps({"packages": packages}))

    prepare(settings)
    fake_run.on("--create-metadata", index_repo)
    return fake_run


def apk(folder, code, signer=SIGNER, package="org.example.app", name=None):
    path = folder / (name or f"{package}_{code}.apk")
    path.write_text(json.dumps({"package": package, "code": code, "signer": signer}))
    return path


def names(folder):
    return sorted(path.name for path in folder.glob("*.apk")) if folder.exists() else []


def runs(fdroid):
    return len(fdroid.named("--create-metadata"))


def test_index_is_built_again_only_when_something_changed(settings, fdroid):
    for code in (1, 2, 3):
        apk(settings.repo, code)
    assert update(settings) is True
    assert runs(fdroid) == 2  # the signer is new
    assert update(settings) is True
    assert runs(fdroid) == 3
    apk(settings.repo, 4)
    assert update(settings) is True
    assert runs(fdroid) == 5  # an old version is removed


def test_problem_with_one_apk_still_builds_the_index(settings, fdroid):
    apk(settings.repo, 1)
    apk(settings.drop, 2)
    fdroid.fail("verify")
    assert update(settings) is False
    assert runs(fdroid) >= 1


def test_second_update_waits_for_the_lock(settings, fdroid):
    with (settings.fdroid / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        second = threading.Thread(target=update, args=(settings,))
        second.start()
        second.join(0.2)
        assert second.is_alive() and not runs(fdroid)
    second.join(5)
    assert not second.is_alive() and runs(fdroid)


def test_apk_with_another_signer_is_rejected(settings, fdroid, caplog):
    apk(settings.drop, 1)
    assert update(settings) is True
    apk(settings.drop, 2, signer=OTHER)
    assert update(settings) is False
    assert len(names(settings.repo)) == 1 and len(names(settings.rejected)) == 1
    assert names(settings.rejected)[0] in caplog.text


def test_two_signers_at_first_sight_keep_only_the_oldest_version(settings, fdroid):
    apk(settings.repo, 2, signer=OTHER)
    apk(settings.repo, 1)
    assert update(settings) is False
    assert names(settings.repo) == ["org.example.app_1.apk"]
    assert names(settings.rejected) == ["org.example.app_2.apk"]


def write_apps(settings, text):
    settings.apps_file.parent.mkdir(exist_ok=True)
    settings.apps_file.write_text(text)


def test_one_failing_app_does_not_stop_the_rest(settings, fdroid, monkeypatch, caplog):
    write_apps(settings, "apps: {bad: {github: a/bad}, good: {github: a/good}}")
    apk(settings.drop, 1)

    def fetch(app, settings):
        if app.name == "bad":
            raise DownloadError("no release")
        file = apk(settings.repo, 1, package="org.example.good", name="good_v1.apk").name
        return Release("v1", file)

    monkeypatch.setattr("fdroid_shelf.update.fetch", fetch)
    monkeypatch.setattr("fdroid_shelf.update.fetch_information", lambda *args: False)
    assert update(settings) is False
    assert "bad: no release" in caplog.text
    assert len(names(settings.repo)) == 2


def test_invalid_apps_file_still_publishes_manual_apks(settings, fdroid, caplog):
    write_apps(settings, "apps: [")
    apk(settings.drop, 1)
    assert update(settings) is False
    [problem] = [record for record in caplog.records if "apps.yaml" in record.message]
    assert "\n" not in problem.message
    assert len(names(settings.repo)) == 1


def test_versions_of_another_signer_do_not_push_out_the_good_one(settings, fdroid):
    apk(settings.repo, 1)
    for code in (2, 3, 4):
        apk(settings.repo, code, signer=OTHER)
    assert update(settings) is False
    assert names(settings.repo) == ["org.example.app_1.apk"]


def test_new_information_is_indexed(settings, fdroid, hub):
    write_apps(settings, "apps: {app: {github: a/b}}")
    file = apk(settings.repo, 1, name="app_v1.apk")
    hub.release("v1", "app.apk", content=file.read_bytes())
    hub.tree("v1", {"fastlane/metadata/android/en-US/short_description.txt": "Short"})
    assert update(settings) is True
    assert runs(fdroid) == 3  # first, new signer, new information
    assert update(settings) is True
    assert runs(fdroid) == 4


def test_failure_getting_information_is_only_a_warning(settings, fdroid, hub, caplog):
    write_apps(settings, "apps: {app: {github: a/b}}")
    file = apk(settings.repo, 1, name="app_v1.apk")
    hub.release("v1", "app.apk", content=file.read_bytes())
    assert update(settings) is True
    assert "app: " in caplog.text and "WARNING" in caplog.text


def test_apk_that_breaks_the_index_does_not_stop_the_rest(settings, fdroid, caplog):
    apk(settings.drop, 1)
    assert update(settings) is True
    apk(settings.drop, None, package="org.example.bad", name="bad.apk")
    apk(settings.drop, 2)
    assert update(settings) is False
    assert len(names(settings.repo)) == 2
    [bad] = names(settings.rejected)
    assert bad.startswith("manual_bad_") and bad in caplog.text
    assert update(settings) is True


def test_failure_without_a_guilty_apk_keeps_them_all(settings, fdroid):
    apk(settings.repo, 1)
    apk(settings.repo, 2)
    fdroid.fail("--create-metadata", output="no space left on device")
    with pytest.raises(IndexingError, match="no space"):
        update(settings)
    assert len(names(settings.repo)) == 2 and names(settings.rejected) == []


def test_apks_set_aside_by_an_interrupted_update_come_back(settings, fdroid):
    settings.suspects.mkdir(parents=True)
    apk(settings.suspects, 1)
    assert update(settings) is True
    assert len(names(settings.repo)) == 1 and names(settings.suspects) == []
