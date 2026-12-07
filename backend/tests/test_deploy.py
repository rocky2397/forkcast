"""The deploy button (D77): what may go online, and what is uploaded. No network."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(f"ops_{name}", ROOT / "ops" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy = load("deploy")
check_live = load("check_live")
SHA = "a" * 40
OLD = "b" * 40


def run(name, conclusion="success", status="completed", app="github-actions"):
    return {"name": name, "status": status, "conclusion": conclusion, "app": {"slug": app}}


def test_the_repos_dockerfile_gets_the_commit():
    text = deploy.pinned((ROOT / "deploy/huggingface/Dockerfile").read_text(), SHA)
    assert check_live.pins(text)["FORKCAST_COMMIT"] == SHA
    # An older commit's Dockerfile has a commit in it already: going back replaces it.
    assert check_live.pins(deploy.pinned(text, OLD))["FORKCAST_COMMIT"] == OLD
    with pytest.raises(deploy.Stop):
        deploy.pinned("FROM python:3.12-slim\n", SHA)


def test_ci_must_have_passed():
    good = [run(n) for n in deploy.CI_CHECKS]
    assert deploy.ci_state(good) == "passed"
    assert deploy.ci_state([]) == "waiting"
    assert deploy.ci_state(good[:2]) == "waiting"
    assert deploy.ci_state([*good[:2], run("e2e", None, "in_progress")]) == "waiting"
    assert deploy.ci_state([*good[:2], run("e2e", "cancelled")]) == "failed: e2e"
    # A failure counts at once, and the button's own run or another app's check never does.
    assert deploy.ci_state([run("backend", "failure")]) == "failed: backend"
    assert deploy.ci_state([*good, run("deploy", "failure")]) == "passed"
    assert deploy.ci_state([*good[:2], run("e2e", app="someone-else")]) == "waiting"


def test_ci_names_are_the_jobs_in_the_workflow():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    assert all(f"\n  {name}:\n" in workflow for name in deploy.CI_CHECKS)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repo with one commit on origin/main and one that isn't on it."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    space = tmp_path / "deploy/huggingface"
    space.mkdir(parents=True)
    (space / "Dockerfile").write_text("ARG FORKCAST_COMMIT=main\nARG CORPUS_URL=https://x/r/tag/corpus.db\n")
    (space / "README.md").write_text("The Space\n")
    git("add", ".")
    git("commit", "-qm", "On main")
    on_main = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", on_main)
    git("commit", "-qm", "Not merged", "--allow-empty")
    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    return on_main, git("rev-parse", "HEAD")


def test_only_a_commit_on_main(repo):
    on_main, unmerged = repo
    assert deploy.resolve("") == on_main
    assert deploy.resolve(f" {on_main[:8]} ") == on_main
    for bad in (unmerged, "main", "--help", "0000000", "abc; rm -rf ."):
        with pytest.raises(deploy.Stop):
            deploy.resolve(bad)


@pytest.fixture
def pressed(repo, monkeypatch, tmp_path):
    """Press the button with CI green and Hugging Face replaced; returns what was sent."""
    sent = {"uploads": [], "checks": []}
    real_run = subprocess.run

    def fake_run(args, **kw):
        if args[0] == "git":
            return real_run(args, **kw)
        sent["checks"].append((args, kw["env"]))
        return subprocess.CompletedProcess(args, sent.get("check_exit", 0))

    monkeypatch.setattr(deploy.subprocess, "run", fake_run)
    monkeypatch.setattr(deploy, "wait_for_ci", lambda sha: None)
    monkeypatch.setattr(deploy, "online_now", lambda: OLD)
    monkeypatch.setattr(deploy, "upload", lambda files, message, token: sent["uploads"].append((files, message)))
    monkeypatch.setenv("HF_TOKEN", "not-a-real-token")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setattr(sys, "argv", ["deploy.py"])
    sent["summary"] = lambda: (tmp_path / "summary.md").read_text()
    return sent


def test_a_deploy_uploads_then_checks(pressed, repo):
    assert deploy.main() == 0
    [(files, message)] = pressed["uploads"]
    assert f"ARG FORKCAST_COMMIT={repo[0]}\n" in files["Dockerfile"] and files["README.md"] == "The Space\n"
    assert message == f"Pin to {repo[0][:7]}"
    [(args, env)] = pressed["checks"]
    assert "--wait" in args and "--dockerfile" in args and "HF_TOKEN" not in env
    assert "is online and works" in pressed["summary"]() and OLD[:7] in pressed["summary"]()
    assert "not-a-real-token" not in pressed["summary"]()


def test_a_failed_live_check_fails_the_run(pressed):
    pressed["check_exit"] = 1
    assert deploy.main() == 1
    assert "check of the live demo failed" in pressed["summary"]() and OLD[:7] in pressed["summary"]()


def test_nothing_is_uploaded_when_it_should_not_be(pressed, repo, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["deploy.py", "--dry-run"])
    assert deploy.main() == 0
    monkeypatch.setattr(sys, "argv", ["deploy.py", "--commit", repo[1]])
    assert deploy.main() == 1
    monkeypatch.setattr(sys, "argv", ["deploy.py"])

    def red(sha):
        raise deploy.Stop("CI failed: e2e. Nothing was deployed.")

    monkeypatch.setattr(deploy, "wait_for_ci", red)
    assert deploy.main() == 1
    monkeypatch.setattr(deploy, "wait_for_ci", lambda sha: None)
    monkeypatch.delenv("HF_TOKEN")
    assert deploy.main() == 1
    assert pressed["uploads"] == [] and pressed["checks"] == []


def test_the_live_check_knows_what_to_expect(tmp_path):
    # The repo's file pins nothing, so any commit will do; a deploy's copy must match.
    assert check_live.expected_pins(ROOT / "deploy/huggingface/Dockerfile")["FORKCAST_COMMIT"] is None
    copy = tmp_path / "Dockerfile"
    copy.write_text(f"ARG FORKCAST_COMMIT={SHA}\n")
    assert check_live.expected_pins(copy)["FORKCAST_COMMIT"] == SHA
