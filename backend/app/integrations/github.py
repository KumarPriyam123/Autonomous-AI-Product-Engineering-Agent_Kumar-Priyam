"""Minimal GitHub REST client for opening fix pull requests.

Uses the Git Data API so a fix is exactly one commit on a fresh branch cut from the
base branch: blobs -> tree (on top of the base tree) -> commit -> ref -> pull request.
Merging is never done here (``merge_pr`` is a forbidden tool): a human reviews and merges.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from ..config import get_settings

_transport: httpx.BaseTransport | None = None  # tests inject httpx.MockTransport


def set_transport(t: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = t


class GitHubError(RuntimeError):
    pass


@dataclass
class PullRequest:
    number: int
    url: str
    branch: str


def configured() -> bool:
    return bool(get_settings().github_token)


def _client() -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        base_url=s.github_api_url,
        headers={"Authorization": f"Bearer {s.github_token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "credresolve-agent"},
        timeout=30, transport=_transport,
    )


def _check(r: httpx.Response, what: str) -> dict:
    if r.status_code >= 300:
        raise GitHubError(f"{what} failed: HTTP {r.status_code} {r.text[:300]}")
    return r.json()


def open_pull_request(*, branch: str, files: dict[str, str], title: str, body: str,
                      message: str) -> PullRequest:
    """files: repo-relative path -> full new content."""
    s = get_settings()
    repo = s.github_repo
    with _client() as gh:
        base = _check(gh.get(f"/repos/{repo}/git/ref/heads/{s.github_base_branch}"), "Reading base branch")
        base_sha = base["object"]["sha"]
        base_commit = _check(gh.get(f"/repos/{repo}/git/commits/{base_sha}"), "Reading base commit")
        tree = []
        for path, content in files.items():
            blob = _check(gh.post(f"/repos/{repo}/git/blobs", json={
                "content": base64.b64encode(content.encode()).decode(), "encoding": "base64"}), "Creating blob")
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        new_tree = _check(gh.post(f"/repos/{repo}/git/trees", json={
            "base_tree": base_commit["tree"]["sha"], "tree": tree}), "Creating tree")
        commit = _check(gh.post(f"/repos/{repo}/git/commits", json={
            "message": message, "tree": new_tree["sha"], "parents": [base_sha]}), "Creating commit")
        r = gh.post(f"/repos/{repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
        if r.status_code == 422:  # branch exists (a retry): move it to the new commit
            _check(gh.patch(f"/repos/{repo}/git/refs/heads/{branch}", json={"sha": commit["sha"], "force": True}),
                   "Updating branch")
        else:
            _check(r, "Creating branch")
        pr = _check(gh.post(f"/repos/{repo}/pulls", json={
            "title": title, "head": branch, "base": s.github_base_branch, "body": body}), "Opening pull request")
        return PullRequest(number=pr["number"], url=pr["html_url"], branch=branch)
