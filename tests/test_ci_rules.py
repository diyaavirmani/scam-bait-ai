"""The repository rule steps of .github/workflows/ci.yml, run with bash in a temp git repository: each fails on a
violation and also when its check cannot run (a grep error must never read as "no match")."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
ZERO = "0" * 40

pytestmark = pytest.mark.skipif(not shutil.which("bash") or not shutil.which("git"), reason="needs bash and git")


def _step(prefix: str) -> str:
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["backend"]["steps"]
    [run] = [s["run"] for s in steps if s.get("name", "").startswith(prefix)]
    return run


def _bash(script: str, cwd: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-e", "-c", script], cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, "EVENT_NAME": "", "PUSH_BEFORE": "", "PR_BASE": "", "PR_HEAD": "",
                               "SHA": "", **env})


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=repo,
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path) -> dict:
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    (r / "a.txt").write_text("plain\n")
    _git(r, "add", "a.txt")
    _git(r, "commit", "-qm", "first")
    first = _git(r, "rev-parse", "HEAD")
    (r / "b.txt").write_text("x \u2014 y\n", encoding="utf-8")
    _git(r, "add", "b.txt")
    _git(r, "commit", "-qm", "second", "-m", "Co-authored-by: Someone <s@example.invalid>")
    second = _git(r, "rev-parse", "HEAD")
    _git(r, "rm", "-q", "b.txt")
    _git(r, "commit", "-qm", "third")
    third = _git(r, "rev-parse", "HEAD")
    return {"dir": r, "first": first, "second": second, "third": third}


def test_text_rule_passes_clean_fails_on_a_violation_and_when_git_grep_cannot_run(repo, tmp_path):
    script = _step("Repository rule, no em dash")
    assert _bash(script, repo["dir"]).returncode == 0
    _git(repo["dir"], "checkout", "-q", repo["second"])
    assert _bash(script, repo["dir"]).returncode == 1
    outside = tmp_path / "not_a_repo"
    outside.mkdir()
    res = _bash(script, outside)
    assert res.returncode != 0 and "could not run" in res.stdout


def test_trailer_rule_checks_the_pushed_range(repo):
    script, r = _step("Repository rule, no Co-authored-by"), repo
    assert _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE=r["first"], SHA=r["third"]).returncode == 1
    assert _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE=r["second"], SHA=r["third"]).returncode == 0
    assert _bash(script, r["dir"], EVENT_NAME="pull_request", PR_BASE=r["first"], PR_HEAD=r["third"]).returncode == 1
    new_branch = _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE=ZERO, SHA=r["third"])
    assert new_branch.returncode == 0 and "1 commit(s) (-n 1 HEAD)" in new_branch.stdout  # no default branch ref
    _git(r["dir"], "update-ref", "refs/remotes/origin/main", r["first"])
    since_default = _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE=ZERO, SHA=r["third"])
    assert since_default.returncode == 1 and "origin/main..HEAD" in since_default.stdout  # a trailer below HEAD
    forced = _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE="3" * 40, SHA=r["third"])
    assert forced.returncode == 1 and "origin/main..HEAD" in forced.stdout
    _git(r["dir"], "update-ref", "refs/remotes/origin/main", r["third"])
    assert _bash(script, r["dir"], EVENT_NAME="push", PUSH_BEFORE=ZERO, SHA=r["third"]).returncode == 0
    _git(r["dir"], "update-ref", "-d", "refs/remotes/origin/main")
    unreadable = _bash(script, r["dir"], EVENT_NAME="pull_request", PR_BASE="2" * 40, PR_HEAD=r["third"])
    assert unreadable.returncode != 0
    _git(r["dir"], "checkout", "-q", r["second"])
    assert _bash(script, r["dir"], EVENT_NAME="workflow_dispatch").returncode == 1
