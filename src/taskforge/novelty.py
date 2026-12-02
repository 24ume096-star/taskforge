"""Upstream novelty guard: a generated feature must not already exist upstream.

The guard looks at the public identifiers a feature introduces. An identifier
that is absent at the base commit but present in the upstream branch's source
means the feature (or a close variant) was implemented after the base commit,
so the task would be leakable and is rejected.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from taskforge import gitops
from taskforge.config import Profile
from taskforge.util import LOG


def upstream_ref(profile: Profile, repo: Path, *, fetch: bool = True) -> tuple[str, str | None]:
    branch = profile.repo.upstream_branch
    if fetch:
        gitops.git(repo, "fetch", "-q", "origin", branch, check=False, timeout=600)
    ref = f"origin/{branch}"
    result = gitops.git(repo, "rev-parse", "--verify", "-q", ref, check=False)
    return ref, (result.stdout.strip() or None) if result.ok else None


def novelty_check(
    profile: Profile, repo: Path, identifiers: list[str], *, fetch: bool = True
) -> dict[str, Any]:
    ref, sha = upstream_ref(profile, repo, fetch=fetch)
    paths = [profile.analysis.source_root]
    rows = []
    verdict = "novel"
    for ident in identifiers:
        at_base = gitops.grep_identifier(repo, profile.repo.base_commit, ident, paths)
        upstream = gitops.grep_identifier(repo, ref, ident, paths) if sha else []
        if at_base:
            status = "exists-at-base"  # not a new name; cannot judge novelty from it
        elif upstream:
            status = "exists-upstream"
            verdict = "exists-upstream"
        else:
            status = "novel"
        rows.append({
            "identifier": ident,
            "status": status,
            "base_hits": len(at_base),
            "upstream_hits": len(upstream),
            "upstream_examples": upstream[:3],
        })
    if rows and all(r["status"] == "exists-at-base" for r in rows):
        # Every "new" name already exists at the base commit: the feature is
        # not new (or the proposal named the wrong identifiers).
        verdict = "exists-at-base"
    elif not rows:
        verdict = "inconclusive"
    if not sha:
        LOG.warning("upstream ref %s not available; novelty check limited to the base commit", ref)
        verdict = "inconclusive" if verdict == "novel" else verdict
    return {"upstream_ref": ref, "upstream_commit": sha, "verdict": verdict, "identifiers": rows}
