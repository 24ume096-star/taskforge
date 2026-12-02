"""The validation gauntlet: every blueprint must pass it before it is published.

Gates (in order):

  structure        blueprint is complete and well formed
  patch            solution touches source (never tests) and applies at base
  novelty          new public identifiers do not exist upstream, and (decided
                   after nop-staging) the fail_to_pass tests do not pass when
                   run against the upstream branch's source
  traceability     every hidden test names its requirements; every requirement is tested
  instruction      requirement document is complete, self-contained, leak-free
  hidden-reqs      asserted texts are specified by the instruction (heuristic)
  oracle-staging   with the reference solution, every feature test and every
                   regression test passes (discovers the feature test ids)
  nop-staging      without it, feature tests fail (tests that already pass are
                   demoted to extra pass_to_pass guards) and regressions pass
  package          Harbor task directory written deterministically
  nop              packaged verifier on the untouched repo -> reward 0.0
  oracle           packaged verifier after solution/solve.sh -> reward 1.0
  flake            repeated nop/oracle runs give identical per-test outcomes
  determinism      re-packaging yields a byte-identical directory
  mutation         patch-scoped mutants are killed by the feature tests
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from taskforge import gitops, lints
from taskforge.blueprint import Blueprint
from taskforge.config import Profile
from taskforge.mutation import run_mutation_testing
from taskforge.novelty import behaviour_probe, novelty_check
from taskforge.novelty import combine as combine_novelty
from taskforge.package import build_package
from taskforge.runners import Backend, LocalBackend, VerifierRun
from taskforge.util import LOG, Timer, now_iso, sha256_tree, write_json


@dataclass
class Gate:
    name: str
    status: str  # pass | warn | fail | skip
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class GauntletOptions:
    flake_runs: int = 3
    mutation: bool = True
    mutation_limit: int = 80
    mutation_threshold: float = 0.70
    min_feature_tests: int = 5
    strict_hidden_requirements: bool = False
    fetch_upstream: bool = True


class GauntletReport:
    def __init__(self, task_id: str, backend: str):
        self.task_id = task_id
        self.backend = backend
        self.gates: list[Gate] = []
        self.timer = Timer()
        self.package: dict[str, Any] = {}
        self.runs: dict[str, Any] = {}
        self.fail_to_pass: list[str] = []
        self.extra_pass_to_pass: list[str] = []
        self.mutation: dict[str, Any] | None = None

    def add(self, name: str, status: str, detail: str, data: dict[str, Any] | None = None) -> Gate:
        gate = Gate(name, status, detail, data or {})
        self.gates.append(gate)
        log = LOG.info if status in ("pass", "skip") else LOG.warning
        log("[%s] %-15s %-4s %s", self.task_id, name, status.upper(), detail)
        return gate

    @property
    def passed(self) -> bool:
        return all(g.status != "fail" for g in self.gates)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "verdict": "accepted" if self.passed else "rejected",
            "backend": self.backend,
            "validated_at": now_iso(),
            "duration_sec": self.timer.elapsed(),
            "gates": [asdict(g) for g in self.gates],
            "package": self.package,
            "runs": self.runs,
            "fail_to_pass": self.fail_to_pass,
            "extra_pass_to_pass": self.extra_pass_to_pass,
            "mutation": None if self.mutation is None else {
                k: v for k, v in self.mutation.items() if k != "mutants"
            },
        }


def _feature_ids(outcomes: dict[str, str], feature_files: list[str]) -> list[str]:
    prefixes = tuple(f"{f}::" for f in feature_files)
    return sorted(n for n in outcomes if n.startswith(prefixes))


def _repo_corpus(local: LocalBackend, profile: Profile) -> str:
    """Text of the repository at the base commit (source + tests)."""
    base = profile.repo.base_commit
    files = gitops.git(local.repo_dir, "ls-tree", "-r", "--name-only", base).stdout.split()
    keep = [f for f in files if f.endswith(".py") and (
        f.startswith(profile.analysis.source_root) or f.startswith(profile.tests.test_dir))]
    return "\n".join(gitops.show_file(local.repo_dir, base, f) or "" for f in keep)


def _outcome_signature(run: VerifierRun, ids: list[str]) -> dict[str, str]:
    outcomes = run.outcomes or (run.grading or {}).get("outcomes", {})
    return {i: outcomes.get(i, "missing") for i in ids}


def run_gauntlet(
    profile: Profile,
    blueprint: Blueprint,
    *,
    backend: Backend,
    local: LocalBackend,
    pass_to_pass: list[str],
    tasks_root: Path,
    evidence_root: Path,
    options: GauntletOptions | None = None,
) -> dict[str, Any]:
    options = options or GauntletOptions()
    tasks_root = Path(tasks_root).resolve()
    evidence_root = Path(evidence_root).resolve()
    report = GauntletReport(blueprint.task_id, backend.name)
    evidence_dir = evidence_root / profile.id / blueprint.task_id
    evidence_dir.mkdir(parents=True, exist_ok=True)
    feature_files = sorted(blueprint.feature_tests)

    def finish() -> dict[str, Any]:
        data = report.to_dict()
        write_json(evidence_dir / "validation.json", data)
        if report.mutation is not None:
            write_json(evidence_dir / "mutation.json", report.mutation)
        return data

    # --- static gates --------------------------------------------------------
    problems = blueprint.structural_problems()
    report.add("structure", "fail" if problems else "pass",
               "; ".join(problems) if problems else "blueprint complete")
    if problems:
        return finish()

    hygiene = lints.patch_hygiene(profile, blueprint)
    worktree = local.worktree(f"check-{blueprint.task_id}")
    with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False) as handle:
        handle.write(blueprint.solution_patch)
        patch_file = Path(handle.name)
    applies = gitops.apply_patch(worktree, patch_file, check_only=True)
    patch_file.unlink(missing_ok=True)
    status = "fail" if hygiene.status == "fail" or not applies.ok else "pass"
    detail = hygiene.detail if applies.ok else f"patch does not apply at base: {applies.tail(5)}"
    report.add("patch", status, detail, hygiene.data)
    if status == "fail":
        return finish()

    novelty = novelty_check(profile, local.repo_dir, blueprint.spec.new_identifiers,
                            fetch=options.fetch_upstream)
    names_detail = (
        f"identifiers {', '.join(blueprint.spec.new_identifiers) or '(none)'} "
        f"checked against {novelty['upstream_ref']} @ {str(novelty['upstream_commit'])[:12]}"
    )
    status, verdict = combine_novelty(novelty["verdict"], None)
    # Final once the behaviour probe has run on the fail_to_pass tests (below).
    novelty_gate = report.add("novelty", status, f"{verdict}: {names_detail}", novelty)

    trace = lints.traceability(blueprint)
    report.add("traceability", trace.status, trace.detail, trace.data)

    quality = lints.instruction_quality(blueprint)
    report.add("instruction", quality.status, quality.detail, quality.data)

    hidden = lints.hidden_requirements(blueprint, _repo_corpus(local, profile))
    if hidden.status == "warn" and options.strict_hidden_requirements:
        hidden.status = "fail"
    report.add("hidden-reqs", hidden.status, hidden.detail, hidden.data)

    if not report.passed:
        return finish()

    # --- dynamic gates -------------------------------------------------------
    staging_root = Path(tempfile.mkdtemp(prefix="tf-staging-"))
    staging = staging_root / blueprint.task_id
    try:
        build_package(profile, blueprint, staging, fail_to_pass=[], pass_to_pass=pass_to_pass)

        oracle = backend.verify(staging, mode="oracle-staging", apply_solution=True)
        report.runs["oracle-staging"] = oracle.summary()
        feature_ids = _feature_ids(oracle.outcomes, feature_files)
        not_passing = [i for i in feature_ids if oracle.outcomes.get(i) != "passed"]
        p2p_failed = (oracle.grading or {}).get("pass_to_pass", {}).get("failed", [])
        ok = oracle.grading is not None and feature_ids and not not_passing and not p2p_failed
        detail = (
            f"{len(feature_ids)} feature tests pass, {len(pass_to_pass) - len(p2p_failed)}/"
            f"{len(pass_to_pass)} regression tests pass with the reference solution"
        )
        if oracle.grading is None:
            detail = f"verifier did not produce a grade: {oracle.error}\n{oracle.log[-2000:]}"
        elif not feature_ids:
            detail = "no feature tests were collected"
        elif not_passing or p2p_failed:
            detail += f"; failing feature tests: {not_passing[:5]}; regressions: {[f['id'] for f in p2p_failed[:5]]}"
        report.add("oracle-staging", "pass" if ok else "fail", detail,
                   {"feature_tests": feature_ids})
        if not ok:
            return finish()

        nop = backend.verify(staging, mode="nop-staging", apply_solution=False)
        report.runs["nop-staging"] = nop.summary()
        already_passing = [i for i in feature_ids if nop.outcomes.get(i) == "passed"]
        fail_to_pass = [i for i in feature_ids if i not in already_passing]
        nop_p2p_failed = (nop.grading or {}).get("pass_to_pass", {}).get("failed", [])
        collect_errors = (nop.grading or {}).get("collect_errors", [])
        status = "pass"
        detail = (
            f"{len(fail_to_pass)} feature tests fail without the solution; "
            f"regressions {len(pass_to_pass) - len(nop_p2p_failed)}/{len(pass_to_pass)} pass"
        )
        if already_passing:
            status = "warn"
            detail += f"; {len(already_passing)} feature tests already pass at base and are demoted to pass_to_pass"
        if collect_errors:
            status = "warn"
            detail += "; feature tests fail at collection time (partial credit is all-or-nothing)"
        if nop_p2p_failed or len(fail_to_pass) < options.min_feature_tests:
            status = "fail"
            if len(fail_to_pass) < options.min_feature_tests:
                detail += f"; fewer than {options.min_feature_tests} fail_to_pass tests"
        report.add("nop-staging", status, detail,
                   {"demoted": already_passing, "collect_errors": len(collect_errors)})
        if status == "fail":
            return finish()
        report.fail_to_pass = fail_to_pass
        report.extra_pass_to_pass = already_passing

        if novelty["upstream_commit"]:
            try:
                probe = behaviour_probe(
                    profile, local.repo_dir, local.workspace / "wt" / "upstream-probe", local.venv_python,
                    novelty["upstream_commit"], blueprint.feature_tests, fail_to_pass,
                )
            except Exception as exc:  # the probe must never crash the gauntlet
                probe = {"verdict": "inconclusive", "error": str(exc)[:500],
                         "passed_upstream": 0, "fail_to_pass": len(fail_to_pass)}
            novelty["behaviour"] = probe
            status, verdict = combine_novelty(novelty["verdict"], probe)
            novelty_gate.status = status
            novelty_gate.detail = (
                f"{verdict}: {names_detail}; {probe['passed_upstream']}/{probe['fail_to_pass']} "
                f"fail_to_pass tests pass on upstream (behaviour probe: {probe['verdict']})"
            )
            (LOG.info if status == "pass" else LOG.warning)(
                "[%s] %-15s %-4s %s", report.task_id, "novelty", status.upper(), novelty_gate.detail)
            if status == "fail":
                return finish()
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    # --- official package ----------------------------------------------------
    task_dir = tasks_root / profile.id / blueprint.task_id
    p2p_final = sorted(set(pass_to_pass) | set(report.extra_pass_to_pass))
    report.package = build_package(profile, blueprint, task_dir,
                                   fail_to_pass=report.fail_to_pass, pass_to_pass=p2p_final)
    report.add("package", "pass",
               f"wrote {task_dir} (sha256 {report.package['content_sha256'][:12]}, "
               f"difficulty {report.package['difficulty']})", report.package)

    nop = backend.verify(task_dir, mode="nop", apply_solution=False)
    report.runs["nop"] = nop.summary()
    report.add("nop", "pass" if nop.reward == 0.0 else "fail",
               f"reward {nop.reward} (expected 0.0)")
    (evidence_dir / "nop.log").write_text(nop.log[-20000:])

    oracle = backend.verify(task_dir, mode="oracle", apply_solution=True)
    report.runs["oracle"] = oracle.summary()
    report.add("oracle", "pass" if oracle.reward == 1.0 else "fail",
               f"reward {oracle.reward} (expected 1.0)")
    (evidence_dir / "oracle.log").write_text(oracle.log[-20000:])

    # --- flake ---------------------------------------------------------------
    if options.flake_runs > 1:
        ids = report.fail_to_pass + p2p_final
        base_sig = (_outcome_signature(nop, ids), _outcome_signature(oracle, ids))
        mismatches = []
        rewards = {"nop": [nop.reward], "oracle": [oracle.reward]}
        for index in range(options.flake_runs - 1):
            rerun_oracle = backend.verify(task_dir, mode=f"oracle-rerun{index + 1}", apply_solution=True)
            rewards["oracle"].append(rerun_oracle.reward)
            if _outcome_signature(rerun_oracle, ids) != base_sig[1]:
                mismatches.append(f"oracle rerun {index + 1}")
        rerun_nop = backend.verify(task_dir, mode="nop-rerun", apply_solution=False)
        rewards["nop"].append(rerun_nop.reward)
        if _outcome_signature(rerun_nop, ids) != base_sig[0]:
            mismatches.append("nop rerun")
        report.add(
            "flake",
            "fail" if mismatches else "pass",
            (f"outcomes differ in: {', '.join(mismatches)}" if mismatches else
             f"{options.flake_runs} oracle and 2 nop runs: identical outcomes for {len(ids)} tests"),
            {"rewards": rewards},
        )

    # --- determinism ---------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="tf-repack-") as tmp:
        again = build_package(profile, blueprint, Path(tmp) / blueprint.task_id,
                              fail_to_pass=report.fail_to_pass, pass_to_pass=p2p_final)
    same = again["content_sha256"] == sha256_tree(task_dir)
    report.add("determinism", "pass" if same else "fail",
               "re-packaging is byte-identical" if same else "re-packaging changed the task directory")

    # --- mutation ------------------------------------------------------------
    if options.mutation:
        result = run_mutation_testing(
            local, task_dir, blueprint.solution_patch, feature_files, report.fail_to_pass,
            source_root=profile.analysis.source_root, limit=options.mutation_limit,
        )
        report.mutation = result
        if result.get("status") != "ok" or result.get("score") is None:
            report.add("mutation", "fail", result.get("detail", "mutation testing failed"))
        else:
            score = result["score"]
            report.add(
                "mutation",
                "pass" if score >= options.mutation_threshold else "fail",
                f"score {score:.0%}: {result['killed']} killed ({result['killed_by_feature_tests']} by the "
                f"feature tests alone), {result['survived']} survived of {result['executed']} mutants "
                f"(threshold {options.mutation_threshold:.0%})",
            )
    else:
        report.add("mutation", "skip", "disabled")

    return finish()
