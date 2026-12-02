"""Git plumbing: clones, detached worktrees, patches and tree queries."""

from __future__ import annotations

import shutil
from pathlib import Path

from taskforge.util import LOG, CmdResult, TaskForgeError, run


def git(repo: Path, *args: str, check: bool = True, timeout: float | None = 600) -> CmdResult:
    return run(["git", "-C", str(repo), *args], check=check, timeout=timeout)


def ensure_clone(url: str, dest: Path, *, fetch: bool = False) -> Path:
    """Clone ``url`` into ``dest`` (full history, needed by the novelty guard)."""
    if (dest / ".git").exists():
        if fetch:
            git(dest, "fetch", "-q", "--tags", "origin", check=False, timeout=900)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    LOG.info("cloning %s -> %s", url, dest)
    run(["git", "clone", "-q", url, str(dest)], check=True, timeout=1800)
    return dest


def has_commit(repo: Path, commit: str) -> bool:
    return git(repo, "cat-file", "-e", f"{commit}^{{commit}}", check=False).ok


def rev_parse(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", ref).stdout.strip()


def add_worktree(repo: Path, path: Path, commit: str) -> Path:
    """Create a detached worktree of ``commit`` at ``path`` (replacing any old one)."""
    remove_worktree(repo, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "-q", "--detach", "--force", str(path), commit)
    return path


def remove_worktree(repo: Path, path: Path) -> None:
    if path.exists():
        git(repo, "worktree", "remove", "--force", str(path), check=False)
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
    git(repo, "worktree", "prune", check=False)


def reset_worktree(path: Path, commit: str) -> None:
    git(path, "reset", "-q", "--hard", commit)
    git(path, "clean", "-q", "-f", "-d", "-x")


def apply_patch(worktree: Path, patch: Path, *, check_only: bool = False) -> CmdResult:
    args = ["apply", "--whitespace=nowarn"]
    if check_only:
        args.append("--check")
    return git(worktree, *args, str(patch), check=False)


def diff_against(worktree: Path, base: str, *, include: list[str] | None = None,
                 exclude: list[str] | None = None) -> str:
    """Unified diff of the worktree (tracked + new files) against ``base``."""
    git(worktree, "add", "-A")
    pathspec = list(include or ["."])
    pathspec += [f":(exclude){p}" for p in (exclude or [])]
    result = git(worktree, "diff", "--cached", "--binary", base, "--", *pathspec)
    git(worktree, "reset", "-q")
    return result.stdout


def grep_identifier(repo: Path, ref: str, identifier: str, paths: list[str]) -> list[str]:
    """Whole-word search for ``identifier`` in ``ref`` restricted to ``paths``."""
    result = git(repo, "grep", "-n", "-w", "-F", "-e", identifier, ref, "--", *paths, check=False)
    if result.returncode not in (0, 1):
        raise TaskForgeError(f"git grep failed: {result.tail()}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def show_file(repo: Path, ref: str, path: str) -> str | None:
    result = git(repo, "show", f"{ref}:{path}", check=False)
    return result.stdout if result.ok else None


def changed_files_in_patch(patch_text: str) -> list[str]:
    files: list[str] = []
    for line in patch_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target != "/dev/null":
                files.append(target[2:] if target.startswith("b/") else target)
        elif line.startswith("--- ") and line[4:].strip() != "/dev/null":
            pass
    # deleted files only appear on the --- side
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            if len(parts) >= 4:
                path = parts[3][2:] if parts[3].startswith("b/") else parts[3]
                if path not in files:
                    files.append(path)
    return files


def added_lines_by_file(patch_text: str) -> dict[str, set[int]]:
    """Map each file in a unified diff to the post-image line numbers it adds."""
    result: dict[str, set[int]] = {}
    current: str | None = None
    new_line = 0
    for line in patch_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            current = None if target == "/dev/null" else (target[2:] if target.startswith("b/") else target)
            if current is not None:
                result.setdefault(current, set())
        elif line.startswith("@@"):
            # @@ -a,b +c,d @@
            try:
                plus = line.split("+", 1)[1].split(" ", 1)[0]
                new_line = int(plus.split(",")[0])
            except (IndexError, ValueError):
                new_line = 0
        elif current is not None and new_line:
            if line.startswith("+"):
                result[current].add(new_line)
                new_line += 1
            elif line.startswith("-"):
                continue
            elif line.startswith("\\"):
                continue
            else:
                new_line += 1
    return result
