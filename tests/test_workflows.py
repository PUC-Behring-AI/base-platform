"""Workflow tests: where every GitHub Actions job runs.

Why it exists: GitHub-hosted minutes have been refused for billing since
2026-12, so every job runs on the org's AWS CodeBuild runner (deploy/ci in
the instance repository). That runner accepts exactly one label form,
`codebuild-gha-linux-<run_id>-<run_attempt>` with an optional single
colon-free `-<image>-<version>-<size>` suffix. Rejected on purpose:
  - the list form `[label, image:...]`: AWS documents it can let a job take
    another job's runner and hang;
  - free-text suffixes such as `-x86`: the job never starts.
A job left on `ubuntu-latest` would sit queued forever, so this test fails
the build before that can happen. A reusable workflow's caller job
(`uses:`) has no runs-on and is skipped; the called file is checked itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).parent.parent / ".github" / "workflows").glob("*.yml"))
PREFIX = "codebuild-gha-linux-${{ github.run_id }}-${{ github.run_attempt }}"
# Optional single suffix: -<image>-<version>-<size>, no colon, no spaces.
LABEL = re.compile(re.escape(PREFIX) + r"(-[a-z0-9]+-[0-9.]+-(small|medium|large))?")


def _runs_on_values(workflow: Path):
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    for name, job in jobs.items():
        if "uses" in job:
            continue
        values = [job["runs-on"]]
        matrix = (job.get("strategy") or {}).get("matrix") or {}
        # A matrix leg may carry its own runner; each of them is checked too.
        for leg in matrix.get("include", []):
            if "runs-on" in leg:
                values.append(leg["runs-on"])
        yield name, values


def test_workflows_found():
    assert WORKFLOWS, "no workflow files found"


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_every_job_runs_on_codebuild(workflow):
    for name, values in _runs_on_values(workflow):
        for value in values:
            assert isinstance(value, str), f"{workflow.name}:{name} uses a list/other form"
            assert LABEL.fullmatch(value), f"{workflow.name}:{name} runs-on {value!r}"
