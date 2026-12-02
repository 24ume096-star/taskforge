"""TaskForge command line interface.

    taskforge doctor
    taskforge baseline      --profile configs/click.toml [--backend docker]
    taskforge analyze       --profile configs/click.toml
    taskforge ideate        --profile ... --llm anthropic|nebius|openai [--count 12] [--select 5]
    taskforge generate      --profile ... --llm anthropic|claude-code [--agent] [--proposal ID]
    taskforge build         --profile ... [--task ID] [--backend docker|local]
    taskforge harbor-check  --profile ... [--task ID]
    taskforge report        --profile ...
    taskforge run           --profile ... --llm anthropic --tasks 5     (everything above)
    taskforge capture       --profile ... --worktree DIR --spec SPEC.json --instruction FILE
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from taskforge import __version__
from taskforge.util import LOG, TaskForgeError, run, setup_logging, write_json


def _paths(args: argparse.Namespace) -> dict[str, Path]:
    return {
        "workspace": Path(args.workspace),
        "blueprints": Path(args.blueprints),
        "tasks": Path(args.tasks),
        "evidence": Path(args.evidence),
    }


def _profile(args):
    from taskforge.config import load_profile
    return load_profile(args.profile)


def _select_blueprints(args, profile) -> list[Path]:
    from taskforge.blueprint import list_blueprints
    root = Path(args.blueprints) / profile.id
    found = list_blueprints(root)
    if getattr(args, "task", None):
        wanted = set(args.task)
        found = [p for p in found if p.name in wanted]
        missing = wanted - {p.name for p in found}
        if missing:
            raise TaskForgeError(f"unknown blueprint(s): {', '.join(sorted(missing))}")
    if not found:
        raise TaskForgeError(f"no blueprints under {root}")
    return found


# ------------------------------------------------------------------ commands


def cmd_doctor(args) -> int:
    from taskforge.harbor import find_harbor, harbor_version
    import os
    checks = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append((name, ok, detail))

    check("python", sys.version_info >= (3, 11), sys.version.split()[0])
    git = run(["git", "--version"])
    check("git", git.ok, git.stdout.strip() or git.stderr.strip())
    docker = run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30)
    check("docker daemon", docker.ok, docker.stdout.strip() or docker.stderr.strip()[:200])
    harbor = find_harbor()
    check("harbor CLI", bool(harbor), harbor_version(harbor) if harbor else "not found (pip install 'harbor==0.25.*')")
    for key_name, backend_name in (("ANTHROPIC_API_KEY", "anthropic"), ("NEBIUS_API_KEY", "nebius"),
                                   ("OPENAI_API_KEY", "openai")):
        present = bool(os.environ.get(key_name))
        check(key_name, present, "set" if present else f"not set (needed for --llm {backend_name})")
    claude = shutil.which(os.environ.get("TASKFORGE_CLAUDE_BIN", "claude"))
    check("claude CLI", bool(claude), claude or "not found (needed for --llm claude-code)")
    for name, ok, detail in checks:
        print(f"{'ok ' if ok else '-- '} {name:<18} {detail}")
    required = {"python", "git", "docker daemon", "harbor CLI"}
    return 0 if all(ok for name, ok, _ in checks if name in required) else 1


def cmd_baseline(args) -> int:
    from taskforge.baseline import compute_baseline, save_baseline
    from taskforge.runners import make_backend
    profile = _profile(args)
    paths = _paths(args)
    backend = make_backend(args.backend, profile, paths["workspace"])
    report = compute_baseline(profile, backend, args.runs)
    path = save_baseline(paths["evidence"], profile, report)
    print(f"base commit {profile.repo.base_commit}: {report['pass_to_pass_count']} pass_to_pass tests, "
          f"all existing tests pass: {report['all_existing_tests_pass']} -> {path}")
    return 0 if report["all_existing_tests_pass"] else 1


def cmd_analyze(args) -> int:
    from taskforge.analysis import repo_map
    from taskforge.runners import LocalBackend
    profile = _profile(args)
    local = LocalBackend(profile, _paths(args)["workspace"])
    local.prepare()
    data = repo_map(profile, local.repo_dir)
    out = local.workspace / "repo_map.json"
    write_json(out, data)
    print(data["rendered"][:4000])
    print(f"\n... {len(data['modules'])} modules, {len(data['test_files'])} test files -> {out}")
    return 0


def _generation_context(args, profile):
    from taskforge.baseline import load_pass_to_pass
    from taskforge.generate import GenerationContext
    from taskforge.llm import make_llm
    from taskforge.runners import LocalBackend
    from taskforge.util import now_iso
    paths = _paths(args)
    local = LocalBackend(profile, paths["workspace"])
    local.prepare()
    run_id = args.run_id or now_iso().replace(":", "").replace("+", "_")
    args.run_id = run_id  # later steps of `taskforge run` reuse this run directory
    run_dir = paths["workspace"].resolve() / profile.id / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    llm = make_llm(args.llm, model=args.model,
                   transcript=Path(args.transcript) if args.transcript else None,
                   record_dir=None if args.llm == "replay" else run_dir / "llm",
                   base_url=args.base_url, api_key_env=args.api_key_env)
    return GenerationContext(
        profile=profile, local=local, llm=llm,
        pass_to_pass=load_pass_to_pass(paths["evidence"], profile),
        tasks_root=paths["tasks"], evidence_root=paths["evidence"],
        blueprints_root=paths["blueprints"], run_dir=run_dir,
        max_rounds=args.max_rounds,
    )


def _existing_specs(args, profile) -> list[dict]:
    from taskforge.blueprint import Blueprint, list_blueprints
    return [Blueprint.load(p).spec.to_dict() for p in list_blueprints(Path(args.blueprints) / profile.id)]


def cmd_ideate(args) -> int:
    from taskforge.generate import choose, ideate
    profile = _profile(args)
    ctx = _generation_context(args, profile)
    existing = _existing_specs(args, profile) if not args.ignore_existing else []
    count = args.count or max(6, 2 * args.select + 2)
    proposals = ideate(ctx, count=count, existing=existing)
    chosen = choose(proposals, args.select, existing)
    write_json(ctx.run_dir / "selection.json", chosen)
    print(f"{len(proposals)} proposals ({sum(p['screening']['accepted'] for p in proposals)} pass screening); "
          f"selected {len(chosen)} for diversity:")
    for item in chosen:
        print(f"  - {item['id']}: {item.get('title')}  {item.get('taxonomy')}")
    print(f"run directory: {ctx.run_dir}")
    return 0


def cmd_generate(args) -> int:
    from taskforge.generate import generate_task, generate_task_with_agent
    from taskforge.util import read_json
    profile = _profile(args)
    ctx = _generation_context(args, profile)
    selection_file = Path(args.selection) if args.selection else ctx.run_dir / "selection.json"
    if not selection_file.exists():
        raise TaskForgeError(f"{selection_file} not found; run `taskforge ideate` first or pass --selection")
    proposals = read_json(selection_file)
    if args.proposal:
        proposals = [p for p in proposals if p["id"] in set(args.proposal)]
    accepted, failed = [], []
    for proposal in proposals:
        try:
            worker = generate_task_with_agent if args.agent else generate_task
            blueprint = worker(ctx, proposal)
            accepted.append(blueprint.task_id)
        except TaskForgeError as exc:
            LOG.error("proposal %s failed: %s", proposal["id"], exc)
            failed.append({"proposal": proposal["id"], "error": str(exc)[:1000]})
    write_json(ctx.run_dir / "generation-summary.json", {"accepted": accepted, "failed": failed,
                                                         "usage": getattr(ctx.llm, "usage", {})})
    print(f"accepted {len(accepted)}: {accepted}; failed {len(failed)}")
    return 0 if accepted else 1


def cmd_build(args) -> int:
    from taskforge.baseline import load_pass_to_pass
    from taskforge.blueprint import Blueprint
    from taskforge.runners import LocalBackend, make_backend
    from taskforge.validate import GauntletOptions, run_gauntlet
    profile = _profile(args)
    paths = _paths(args)
    local = LocalBackend(profile, paths["workspace"])
    local.prepare()
    backend = local if args.backend == "local" else make_backend(args.backend, profile, paths["workspace"])
    backend.prepare()
    p2p = load_pass_to_pass(paths["evidence"], profile)
    options = GauntletOptions(
        flake_runs=args.flake_runs, mutation=not args.no_mutation, mutation_limit=args.mutation_limit,
        mutation_threshold=args.mutation_threshold, strict_hidden_requirements=args.strict,
    )
    verdicts = {}
    for path in _select_blueprints(args, profile):
        report = run_gauntlet(profile, Blueprint.load(path), backend=backend, local=local, pass_to_pass=p2p,
                              tasks_root=paths["tasks"], evidence_root=paths["evidence"], options=options)
        verdicts[report["task_id"]] = report["verdict"]
    for task_id, verdict in verdicts.items():
        print(f"{verdict:>9}  {task_id}")
    return 0 if all(v == "accepted" for v in verdicts.values()) else 1


def cmd_harbor_check(args) -> int:
    from taskforge.harbor import find_harbor, harbor_check
    profile = _profile(args)
    paths = _paths(args)
    harbor = find_harbor()
    if not harbor:
        raise TaskForgeError("harbor CLI not found; pip install 'harbor==0.25.*'")
    tasks_root = paths["tasks"] / profile.id
    task_dirs = sorted(p.parent for p in tasks_root.glob("*/task.toml"))
    if args.task:
        task_dirs = [p for p in task_dirs if p.name in set(args.task)]
    jobs_root = Path(args.jobs_dir) if args.jobs_dir else paths["workspace"].resolve() / profile.id / "harbor-jobs"
    ok = True
    for task_dir in task_dirs:
        record = harbor_check(harbor, task_dir, jobs_root, agents=tuple(args.agents.split(",")))
        evidence_dir = paths["evidence"] / profile.id / task_dir.name
        write_json(evidence_dir / "harbor.json", record)
        _copy_harbor_artifacts(record, evidence_dir / "harbor")
        rewards = {a: r["rewards"] for a, r in record["runs"].items()}
        print(f"{record['verdict']:>5}  {task_dir.name}  {rewards}  lint clean={record.get('lint', {}).get('clean')}")
        ok &= record["verdict"] == "pass"
    return 0 if ok else 1


def _copy_harbor_artifacts(record: dict, dest: Path) -> None:
    for agent, run_record in record["runs"].items():
        job = run_record.get("job_dir")
        if not job:
            continue
        for trial in Path(job).glob("*/result.json"):
            target = dest / agent
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(trial, target / "trial-result.json")
            for name in ("reward.txt", "test-stdout.txt"):
                source = trial.parent / "verifier" / name
                if source.exists():
                    shutil.copyfile(source, target / name)


def cmd_report(args) -> int:
    from taskforge.report import build_report
    profile = _profile(args)
    paths = _paths(args)
    out = build_report(profile, paths["blueprints"], paths["tasks"], paths["evidence"])
    print(f"wrote {out['markdown']} and {out['html']}")
    return 0


def cmd_capture(args) -> int:
    from taskforge.capture import capture_blueprint
    from taskforge.util import now_iso, read_json
    profile = _profile(args)
    spec = read_json(Path(args.spec))
    instruction = Path(args.instruction).read_text()
    provenance = {
        "generator": {"kind": args.kind, "backend": args.backend_name, "model": args.model or "unspecified"},
        "pipeline_version": __version__, "captured_at": now_iso(), "base_commit": profile.repo.base_commit,
    }
    bp = capture_blueprint(profile, Path(args.worktree), Path(args.blueprints) / profile.id / spec["task_id"],
                           spec=spec, instruction=instruction, provenance=provenance)
    print(f"captured {bp.task_id} -> {bp.root}")
    return 0


def cmd_run(args) -> int:
    """Full factory: baseline (if missing) -> ideate -> generate -> build -> harbor-check -> report."""
    from taskforge.baseline import baseline_path
    profile = _profile(args)
    if not baseline_path(Path(args.evidence), profile).exists():
        args.runs = None
        cmd_baseline(args)
    cmd_ideate(args)
    status = cmd_generate(args)
    args.task = None
    status |= cmd_build(args)
    if not args.skip_harbor:
        status |= cmd_harbor_check(args)
    cmd_report(args)
    return status


# -------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taskforge", description="Coding Task Factory for Harbor")
    parser.add_argument("--version", action="version", version=f"taskforge {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--workspace", default=".taskforge", help="scratch clones, venvs, runs")
    parser.add_argument("--blueprints", default="blueprints")
    parser.add_argument("--tasks", default="tasks")
    parser.add_argument("--evidence", default="evidence")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_profile(p):
        p.add_argument("--profile", required=True, help="repository profile, e.g. configs/click.toml")
        return p

    def with_llm(p):
        p.add_argument("--llm", choices=["anthropic", "openai", "nebius", "claude-code", "replay"],
                       default="anthropic",
                       help="model backend; nebius = Nebius Token Factory (DeepSeek V4.1 Flash), "
                            "openai = any OpenAI-compatible endpoint")
        p.add_argument("--model", help="model id, e.g. claude-opus-5-5 (default from TASKFORGE_MODEL)")
        p.add_argument("--base-url", help="OpenAI-compatible base URL ending in /v1 (--llm openai/nebius)")
        p.add_argument("--api-key-env", help="environment variable holding the API key (--llm openai/nebius)")
        p.add_argument("--transcript", help="recorded llm/ directory for --llm replay")
        p.add_argument("--run-id", help="reuse a run directory under .taskforge/<repo>/runs/")
        p.add_argument("--max-rounds", type=int, default=3, help="repair rounds per stage")
        return p

    def with_build(p):
        p.add_argument("--backend", choices=["docker", "local"], default="docker")
        p.add_argument("--flake-runs", type=int, default=3)
        p.add_argument("--no-mutation", action="store_true")
        p.add_argument("--mutation-limit", type=int, default=80)
        p.add_argument("--mutation-threshold", type=float, default=0.70)
        p.add_argument("--strict", action="store_true", help="hidden-requirement warnings fail the build")

    sub.add_parser("doctor", help="check the local toolchain").set_defaults(func=cmd_doctor)

    p = with_profile(sub.add_parser("baseline", help="verify the base commit and build pass_to_pass"))
    p.add_argument("--backend", choices=["docker", "local"], default="docker")
    p.add_argument("--runs", type=int)
    p.set_defaults(func=cmd_baseline)

    with_profile(sub.add_parser("analyze", help="print the repository API map")).set_defaults(func=cmd_analyze)

    p = with_llm(with_profile(sub.add_parser("ideate", help="propose and select diverse features")))
    p.add_argument("--count", type=int, help="proposals to request (default: max(6, 2*select+2))")
    p.add_argument("--select", type=int, default=5)
    p.add_argument("--ignore-existing", action="store_true")
    p.set_defaults(func=cmd_ideate)

    p = with_profile(sub.add_parser("generate", help="turn selected proposals into blueprints"))
    with_llm(p)
    p.add_argument("--selection", help="selection.json from ideate (default: the run directory's)")
    p.add_argument("--proposal", action="append", help="only these proposal ids")
    p.add_argument("--agent", action="store_true", help="Claude Code works as an agent in a worktree")
    p.set_defaults(func=cmd_generate)

    p = with_profile(sub.add_parser("build", help="validate blueprints and write Harbor tasks"))
    with_build(p)
    p.add_argument("--task", action="append", help="only these blueprint ids")
    p.set_defaults(func=cmd_build)

    p = with_profile(sub.add_parser("harbor-check", help="run harbor nop/oracle on built tasks"))
    p.add_argument("--task", action="append")
    p.add_argument("--agents", default="nop,oracle")
    p.add_argument("--jobs-dir")
    p.set_defaults(func=cmd_harbor_check)

    with_profile(sub.add_parser("report", help="write evidence/REPORT.md and dashboard")).set_defaults(func=cmd_report)

    p = with_profile(sub.add_parser("capture", help="capture a blueprint from an edited worktree"))
    p.add_argument("--worktree", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--instruction", required=True)
    p.add_argument("--kind", default="manual")
    p.add_argument("--backend-name", default="human")
    p.add_argument("--model")
    p.set_defaults(func=cmd_capture)

    p = with_profile(sub.add_parser("run", help="the whole factory end to end"))
    with_llm(p)
    with_build(p)
    p.add_argument("--count", type=int, help="proposals to request (default: max(6, 2*select+2))")
    p.add_argument("--select", type=int, default=5)
    p.add_argument("--ignore-existing", action="store_true")
    p.add_argument("--selection")
    p.add_argument("--proposal", action="append")
    p.add_argument("--agent", action="store_true")
    p.add_argument("--skip-harbor", action="store_true")
    p.add_argument("--agents", default="nop,oracle")
    p.add_argument("--jobs-dir")
    p.set_defaults(func=cmd_run, task=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose)
    try:
        return args.func(args)
    except TaskForgeError as exc:
        LOG.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
