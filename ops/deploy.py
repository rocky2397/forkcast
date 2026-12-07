#!/usr/bin/env python3
"""Put a version of Forkcast online as the public demo (D77).

    python3 ops/deploy.py --dry-run            # what would go online, changing nothing
    python3 ops/deploy.py                      # the latest commit on main
    python3 ops/deploy.py --commit 06d16ba     # an older one, to go back to it

The "Deploy the demo" button on GitHub runs this
(.github/workflows/deploy.yml). In order:

  1. The commit must be on main.
  2. Its CI checks must have passed; still running, it waits for them.
  3. The Space's files, as they were in that commit, are uploaded to Hugging
     Face with FORKCAST_COMMIT set to it, and the Space rebuilds itself.
  4. ops/check_live.py waits for the build and checks the demo.

Uploading needs HF_TOKEN in the environment: a Hugging Face token that can
write to this one Space (DEPLOY.md says how to make it). It is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "rocky2397/forkcast"
SPACE = "rockyyyy2397/forkcast"
FILES = ("Dockerfile", "README.md")  # everything the Space holds
CI_CHECKS = ("backend", "frontend", "e2e")  # the jobs in .github/workflows/ci.yml
CI_WAIT_SECONDS = 20 * 60
BUILD_WAIT_SECONDS = 15 * 60
PIN = re.compile(r"^ARG FORKCAST_COMMIT=(\S+)", re.M)


class Stop(Exception):
    """Why nothing was deployed, in words for the person who pressed the button."""


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise Stop(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout


def resolve(commit: str) -> str:
    """The full id of a commit on main; the latest one when left empty."""
    commit = commit.strip()
    if not commit:
        return git("rev-parse", "origin/main").strip()
    if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
        raise Stop(f"{commit!r} isn't a commit id: 7 to 40 digits and letters a to f.")
    try:
        sha = git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").strip()
        git("merge-base", "--is-ancestor", sha, "origin/main")
    except Stop:
        raise Stop(f"{commit} isn't on main, and only main goes online.") from None
    return sha


def pinned(dockerfile: str, sha: str) -> str:
    """The Space's Dockerfile, building exactly this commit."""
    text, n = PIN.subn(f"ARG FORKCAST_COMMIT={sha}", dockerfile)
    if n != 1:
        raise Stop(f"Expected one ARG FORKCAST_COMMIT line in the Space's Dockerfile, found {n}.")
    return text


def ci_state(runs: list[dict]) -> str:
    """'passed', 'waiting', or 'failed: <names>', from GitHub's check runs."""
    ours = {r["name"]: r for r in runs
            if r["name"] in CI_CHECKS and (r.get("app") or {}).get("slug") == "github-actions"}
    failed = [n for n in CI_CHECKS
              if n in ours and ours[n]["status"] == "completed" and ours[n]["conclusion"] != "success"]
    if failed:
        return "failed: " + ", ".join(failed)
    if all(n in ours and ours[n]["status"] == "completed" for n in CI_CHECKS):
        return "passed"
    return "waiting"


def get(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "forkcast-deploy"} | (headers or {}))
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def wait_for_ci(sha: str) -> None:
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    url = f"https://api.github.com/repos/{REPO}/commits/{sha}/check-runs?per_page=100"
    deadline = time.time() + CI_WAIT_SECONDS
    said = False
    while True:
        state = ci_state(json.loads(get(url, headers))["check_runs"])
        if state == "passed":
            return print("CI passed on it.", flush=True)
        if state != "waiting":
            raise Stop(f"CI {state}. Nothing was deployed.")
        if time.time() >= deadline:
            raise Stop("CI hasn't finished on it. Nothing was deployed; try again once it has passed.")
        if not said:
            print("Waiting for CI to finish on it...", flush=True)
            said = True
        time.sleep(30)


def online_now() -> str | None:
    """The commit the Space pins at the moment, to go back to; None if unreadable."""
    try:
        m = PIN.search(get(f"https://huggingface.co/spaces/{SPACE}/raw/main/Dockerfile").decode())
    except OSError:
        return None
    return m.group(1) if m else None


def upload(files: dict[str, str], message: str, token: str) -> None:
    from huggingface_hub import CommitOperationAdd, HfApi
    from huggingface_hub.errors import HfHubHTTPError

    try:
        HfApi(token=token).create_commit(
            repo_id=SPACE, repo_type="space", commit_message=message,
            operations=[CommitOperationAdd(path, text.encode()) for path, text in files.items()])
    except HfHubHTTPError as e:
        status = e.response.status_code if e.response is not None else "no answer"
        raise Stop(f"Hugging Face refused the upload ({status}). "
                   "Is HF_TOKEN still valid, with write access to the Space?") from None


def summarize(text: str) -> None:
    """Print it, and show it on the GitHub run's page."""
    print("\n" + text, flush=True)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as f:
            f.write(text + "\n")


def deploy(commit: str, dry_run: bool) -> int:
    sha = resolve(commit)
    subject = git("log", "-1", "--format=%s", sha).strip()
    print(f"Version {sha[:7]}: {subject}", flush=True)
    files = {name: git("show", f"{sha}:deploy/huggingface/{name}") for name in FILES}
    files["Dockerfile"] = pinned(files["Dockerfile"], sha)
    token = os.environ.get("HF_TOKEN")
    if not dry_run and not token:
        raise Stop("HF_TOKEN isn't set, so Hugging Face would refuse the upload. DEPLOY.md says how to make one.")
    wait_for_ci(sha)
    before = online_now()
    if dry_run:
        print(f"Dry run: nothing uploaded. Online now: {before and before[:7]}; this would put {sha[:7]} online.")
        return 0

    upload(files, f"Pin to {sha[:7]}", token)
    print("Uploaded; Hugging Face is building it.", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        dockerfile = Path(tmp) / "Dockerfile"
        dockerfile.write_text(files["Dockerfile"])
        env = {k: v for k, v in os.environ.items() if k != "HF_TOKEN"}  # the check doesn't need it
        checked = subprocess.run([sys.executable, "-u", str(ROOT / "ops" / "check_live.py"),
                                  "--wait", str(BUILD_WAIT_SECONDS), "--dockerfile", str(dockerfile)], env=env)
    lines = [f"**{sha[:7]} is online and works.**" if checked.returncode == 0
             else f"**{sha[:7]} was uploaded, but the check of the live demo failed.** The log says what."]
    if before and before != sha:
        lines.append(f"Before it: `{before[:7]}`. To go back, press the button again with that version.")
    summarize("\n\n".join(lines))
    return checked.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--commit", default="", help="a commit on main (default: the latest)")
    ap.add_argument("--dry-run", action="store_true", help="check everything, upload nothing")
    args = ap.parse_args()
    try:
        return deploy(args.commit, args.dry_run)
    except Stop as e:
        summarize(f"**Not deployed.** {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
