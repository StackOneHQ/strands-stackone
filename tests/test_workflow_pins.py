"""A tag or branch ref (``@v4``, ``@release/v1``) can be moved by whoever controls the action repo,
and the publish workflow mints an OIDC token that can upload to PyPI, so every action is SHA-pinned."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
IMAGE_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def _workflows() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        yield path.name, yaml.safe_load(path.read_text()) or {}


def _action_refs() -> list[tuple[str, str]]:
    refs = []
    for name, workflow in _workflows():
        for job_id, job in (workflow.get("jobs") or {}).items():
            if "uses" in job:
                refs.append((f"{name} jobs.{job_id}", str(job["uses"])))
            for index, step in enumerate(job.get("steps") or []):
                if "uses" in step:
                    refs.append((f"{name} jobs.{job_id}.steps[{index}]", str(step["uses"])))
    return refs


def _is_pinned(target: str) -> bool:
    if target.startswith("./"):
        return True
    if target.startswith("docker://"):
        return bool(IMAGE_DIGEST.search(target))
    return bool(FULL_SHA.match(target.partition("@")[2]))


def _grants_oidc(permissions: object) -> bool:
    if isinstance(permissions, str):
        return permissions == "write-all"
    return isinstance(permissions, dict) and permissions.get("id-token") == "write"


def test_workflows_use_actions() -> None:
    assert _action_refs(), f"no 'uses' entries found under {WORKFLOWS}"


def test_actions_pinned_to_commit_sha() -> None:
    unpinned = [f"{location}: {target}" for location, target in _action_refs() if not _is_pinned(target)]
    assert not unpinned, "actions not pinned to a full commit SHA:\n" + "\n".join(unpinned)


def test_oidc_token_only_in_publish_job() -> None:
    """Only the job that uploads to PyPI may mint an OIDC token; build, check and CI jobs run repo code."""
    granted = []
    for name, workflow in _workflows():
        if _grants_oidc(workflow.get("permissions")):
            granted.append(f"{name} (workflow level)")
        for job_id, job in (workflow.get("jobs") or {}).items():
            if _grants_oidc(job.get("permissions")):
                granted.append(f"{name} jobs.{job_id}")
    assert granted == ["publish.yml jobs.publish"]


def test_checkout_does_not_persist_token() -> None:
    """No job pushes back, so the GITHUB_TOKEN must not stay in git config for later steps to read."""
    persisted = [
        f"{name} jobs.{job_id}"
        for name, workflow in _workflows()
        for job_id, job in (workflow.get("jobs") or {}).items()
        for step in job.get("steps") or []
        if str(step.get("uses", "")).startswith("actions/checkout@")
        and (step.get("with") or {}).get("persist-credentials") is not False
    ]
    assert not persisted, "checkout steps persisting credentials:\n" + "\n".join(persisted)
