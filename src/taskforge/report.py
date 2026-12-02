"""Evidence report: one Markdown file and one self-contained HTML dashboard
summarising baseline, validation gauntlet, Harbor runs, mutation testing and
task variation for every task of a repository profile."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from taskforge import __version__, taxonomy
from taskforge.blueprint import Blueprint, list_blueprints
from taskforge.config import Profile
from taskforge.util import now_iso, read_json, write_json, write_text


def _load(path: Path) -> Any:
    return read_json(path) if path.exists() else None


def _gate(validation: dict | None, name: str) -> dict:
    for gate in (validation or {}).get("gates", []):
        if gate["name"] == name:
            return gate
    return {}


def _fmt_reward(value: Any) -> str:
    return "–" if value is None else f"{float(value):.1f}"


def collect(profile: Profile, blueprints_root: Path, tasks_root: Path, evidence_root: Path) -> dict[str, Any]:
    evidence_dir = evidence_root / profile.id
    baseline = _load(evidence_dir / "baseline.json") or {}
    rows = []
    specs = []
    for bp_dir in list_blueprints(blueprints_root / profile.id):
        blueprint = Blueprint.load(bp_dir)
        spec = blueprint.spec
        task_evidence = evidence_dir / spec.task_id
        validation = _load(task_evidence / "validation.json")
        harbor = _load(task_evidence / "harbor.json")
        mutation = (validation or {}).get("mutation") or {}
        package = (validation or {}).get("package") or {}
        trace = _gate(validation, "traceability").get("data", {})
        probe = _gate(validation, "novelty").get("data", {}).get("behaviour") or {}
        source_files = package.get("patch", {}).get("source_files", [])
        specs.append(spec.to_dict() | {"source_files": source_files})
        runs = (harbor or {}).get("runs", {})
        rows.append({
            "task_id": spec.task_id,
            "title": spec.title,
            "taxonomy": spec.taxonomy,
            "requirements": len(spec.requirements),
            "difficulty": package.get("difficulty"),
            "difficulty_score": package.get("difficulty_score"),
            "fail_to_pass": package.get("fail_to_pass"),
            "pass_to_pass": package.get("pass_to_pass"),
            "lines_added": package.get("patch", {}).get("lines_added"),
            "source_files": source_files,
            "verdict": (validation or {}).get("verdict", "not built"),
            "backend": (validation or {}).get("backend"),
            "gates": {g["name"]: g["status"] for g in (validation or {}).get("gates", [])},
            "gauntlet_nop": (validation or {}).get("runs", {}).get("nop", {}).get("reward"),
            "gauntlet_oracle": (validation or {}).get("runs", {}).get("oracle", {}).get("reward"),
            "flake": _gate(validation, "flake").get("data", {}).get("rewards"),
            "harbor_nop": runs.get("nop", {}).get("rewards"),
            "harbor_oracle": runs.get("oracle", {}).get("rewards"),
            "harbor_lint_clean": (harbor or {}).get("lint", {}).get("clean"),
            "harbor_version": (harbor or {}).get("harbor"),
            "mutation_score": mutation.get("score"),
            "mutants": mutation.get("executed"),
            "killed": mutation.get("killed"),
            "survivors": [
                {k: s.get(k) for k in ("id", "operator", "original", "replacement")}
                for s in mutation.get("survivors", [])
            ],
            "traceability": {"tests": trace.get("tests"), "uncovered": trace.get("uncovered_requirements")},
            "hidden_requirements": _gate(validation, "hidden-reqs").get("detail"),
            "content_sha256": package.get("content_sha256"),
            "generator": blueprint.provenance.get("generator", {}),
            "human_edits": blueprint.provenance.get("human_edits", []),
            "upstream_probe": {k: probe.get(k) for k in ("commit", "verdict", "passed_upstream", "fail_to_pass")}
            if probe else None,
        })
    return {
        "generated_at": now_iso(),
        "taskforge_version": __version__,
        "repo": profile.repo.name,
        "base_ref": profile.repo.base_ref,
        "base_commit": profile.repo.base_commit,
        "baseline": {k: v for k, v in baseline.items() if k != "pass_to_pass"},
        "tasks": rows,
        "variation": taxonomy.variation_report(specs) if len(specs) > 1 else None,
    }


def _ok(flag: bool | None) -> str:
    return "✅" if flag else ("–" if flag is None else "❌")


def render_markdown(data: dict[str, Any]) -> str:
    base = data["baseline"]
    runs = base.get("runs", [])
    lines = [
        f"# TaskForge evidence report — {data['repo']}",
        "",
        f"Generated {data['generated_at']} by TaskForge {data['taskforge_version']}.",
        "",
        "## Baseline",
        "",
        f"- Base: `{data['base_ref']}` @ `{data['base_commit']}`",
        f"- Collected tests: {base.get('collected')} · pass_to_pass: **{base.get('pass_to_pass_count')}**"
        f" · skipped/xfail: {base.get('skipped_or_xfail')} · flaky: {len(base.get('flaky', []))}"
        f" · failing at base: {len(base.get('failing_at_base', []))}",
        f"- All existing tests pass at the base commit: **{base.get('all_existing_tests_pass')}**"
        f" ({len(runs)} runs on the `{base.get('backend')}` backend, networking disabled)",
        "",
        "## Validation matrix",
        "",
        "| Task | Difficulty | F2P | P2P | Gauntlet nop | Gauntlet oracle | Harbor nop | Harbor oracle | harbor lint | Flake | Mutation | F2P passing upstream | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in data["tasks"]:
        h_nop = ", ".join(_fmt_reward(r) for r in row["harbor_nop"] or []) or "–"
        h_or = ", ".join(_fmt_reward(r) for r in row["harbor_oracle"] or []) or "–"
        flake = row["gates"].get("flake", "–")
        score = "–" if row["mutation_score"] is None else f"{row['mutation_score']:.0%} ({row['killed']}/{row['mutants']})"
        probe = row.get("upstream_probe")
        upstream = "–" if not probe else f"{probe['passed_upstream']}/{probe['fail_to_pass']}"
        lines.append(
            f"| `{row['task_id']}` | {row['difficulty']} | {row['fail_to_pass']} | {row['pass_to_pass']} | "
            f"{_fmt_reward(row['gauntlet_nop'])} | {_fmt_reward(row['gauntlet_oracle'])} | {h_nop} | {h_or} | "
            f"{_ok(row['harbor_lint_clean'])} | {flake} | {score} | {upstream} | **{row['verdict']}** |"
        )
    lines += [
        "",
        "Expected: nop = 0.0 (feature tests fail, regressions pass), oracle = 1.0 (everything passes).",
        "Gauntlet runs use TaskForge's Docker backend (the task's own Dockerfile, `--network none`);",
        "Harbor runs are real `harbor run -a nop|oracle -k 1 --no-delete -y` jobs.",
        "\"F2P passing upstream\" is the novelty gate's behaviour probe: the hidden fail_to_pass tests",
        "run against the upstream branch's source; 0 means the feature does not exist upstream under any name.",
        "",
        "## Provenance",
        "",
        "| Task | Generator | Backend | Model | Human edits |",
        "|---|---|---|---|---|",
    ]
    for row in data["tasks"]:
        gen = row.get("generator") or {}
        edits = row.get("human_edits") or []
        edit_text = "; ".join(f"{e.get('file')}: {e.get('change')}" for e in edits) or "none"
        lines.append(f"| `{row['task_id']}` | {gen.get('kind', '–')} | {gen.get('backend', '–')} | "
                     f"{gen.get('model', '–')} | {edit_text} |")
    lines += [
        "",
        "## Gates per task",
        "",
    ]
    gate_names = []
    for row in data["tasks"]:
        for name in row["gates"]:
            if name not in gate_names:
                gate_names.append(name)
    lines.append("| Task | " + " | ".join(gate_names) + " |")
    lines.append("|---|" + "---|" * len(gate_names))
    for row in data["tasks"]:
        lines.append(f"| `{row['task_id']}` | " + " | ".join(row["gates"].get(g, "–") for g in gate_names) + " |")
    variation = data.get("variation")
    if variation:
        lines += [
            "",
            "## Task variation",
            "",
            "| Task | Subsystem | Change kind | Interaction | Rule type | Source files | Requirements |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in data["tasks"]:
            tax = row["taxonomy"]
            files = ", ".join(f"`{f.rsplit('/', 1)[-1]}`" for f in row["source_files"])
            lines.append(
                f"| `{row['task_id']}` | {tax.get('subsystem')} | {tax.get('change_kind')} | "
                f"{tax.get('interaction')} | {tax.get('rule_type')} | {files} | {row['requirements']} |"
            )
        distinct = variation["distinct_values_per_axis"]
        lines += [
            "",
            f"Distinct values per axis: {', '.join(f'{k} {v}/{len(data['tasks'])}' for k, v in distinct.items())}.",
            f"Minimum pairwise distance {variation['min_distance']} (closest pair: "
            f"{' / '.join(variation['closest_pair'])}); highest requirement-text similarity "
            f"{variation['max_text_similarity']}.",
            "",
            "| Pair | Axis distance | Text distance | File distance | Total |",
            "|---|---|---|---|---|",
        ]
        for pair in variation["pairwise"]:
            lines.append(f"| {pair['a']} / {pair['b']} | {pair['axis']} | {pair['text']} | {pair['files']} | {pair['total']} |")
    lines += ["", "## Surviving mutants", ""]
    any_survivor = False
    for row in data["tasks"]:
        for survivor in row["survivors"]:
            any_survivor = True
            lines.append(f"- `{row['task_id']}` {survivor['id']}: `{survivor['original']}` → `{survivor['replacement']}`")
    if not any_survivor:
        lines.append("None.")
    lines += [
        "",
        "## Reproduce",
        "",
        "```bash",
        "taskforge baseline     --profile configs/click.toml          # green base + pass_to_pass inventory",
        "taskforge build        --profile configs/click.toml          # gauntlet + packages",
        "taskforge harbor-check --profile configs/click.toml          # real harbor nop/oracle",
        "taskforge report       --profile configs/click.toml",
        "```",
        "",
    ]
    return "\n".join(lines)


def render_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data).replace("</", "<\\/")
    title = html.escape(f"TaskForge — {data['repo']}")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{--bg:#0f1115;--card:#171a21;--line:#262b36;--text:#e6e8ee;--muted:#9aa3b2;--ok:#3ecf8e;--bad:#ff6b6b;--warn:#f5c451;--accent:#7aa2ff}}
@media (prefers-color-scheme: light){{:root{{--bg:#f7f8fa;--card:#fff;--line:#e4e7ec;--text:#14171f;--muted:#5b6474}}}}
*{{box-sizing:border-box}}body{{margin:0;font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text)}}
main{{max-width:1180px;margin:0 auto;padding:28px 18px}}h1{{font-size:22px;margin:0 0 4px}}h2{{font-size:16px;margin:28px 0 10px}}
.muted{{color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}}.kpi b{{display:block;font-size:22px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.03em}}
.pill{{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;border:1px solid var(--line)}}.ok{{color:var(--ok)}}.bad{{color:var(--bad)}}.warn{{color:var(--warn)}}
.bar{{height:8px;background:var(--line);border-radius:99px;overflow:hidden;min-width:90px}}.bar i{{display:block;height:100%;background:var(--accent)}}
code{{font:12px ui-monospace,SFMono-Regular,Menlo,monospace}}
</style></head><body><main>
<h1>{title}</h1><div class="muted" id="sub"></div>
<div class="grid" id="kpis" style="margin-top:16px"></div>
<h2>Validation matrix</h2><table id="matrix"></table>
<h2>Gates</h2><table id="gates"></table>
<h2>Variation</h2><table id="variation"></table>
</main>
<script id="data" type="application/json">{payload}</script>
<script>
const d = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '–').replace(/[&<>]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;'}})[c]);
const pill = (v, good) => `<span class="pill ${{v===good?'ok':(v==='warn'?'warn':'bad')}}">${{esc(v)}}</span>`;
const r = v => v==null ? '–' : Number(v).toFixed(1);
document.getElementById('sub').textContent = `${{d.base_ref}} @ ${{d.base_commit}} · generated ${{d.generated_at}} · TaskForge ${{d.taskforge_version}}`;
const t = d.tasks, accepted = t.filter(x => x.verdict === 'accepted').length;
const ms = t.filter(x => x.mutation_score != null).map(x => x.mutation_score);
const kpis = [['Tasks accepted', `${{accepted}}/${{t.length}}`], ['pass_to_pass per task', d.baseline.pass_to_pass_count],
  ['Feature tests', t.reduce((a,x)=>a+(x.fail_to_pass||0),0)], ['Mean mutation score', ms.length ? Math.round(100*ms.reduce((a,b)=>a+b,0)/ms.length)+'%' : '–'],
  ['Harbor nop/oracle', t.every(x => (x.harbor_nop||[]).every(v=>v===0) && (x.harbor_oracle||[]).every(v=>v===1) && (x.harbor_nop||[]).length) ? 'all 0.0 / 1.0' : 'see table'],
  ['Min task distance', d.variation ? d.variation.min_distance : '–'],
  ['F2P passing upstream', t.some(x => x.upstream_probe) ? t.reduce((a,x)=>a+((x.upstream_probe||{{}}).passed_upstream||0),0) : '–']];
document.getElementById('kpis').innerHTML = kpis.map(([k,v]) => `<div class="kpi"><span class="muted">${{k}}</span><b>${{esc(v)}}</b></div>`).join('');
document.getElementById('matrix').innerHTML = '<tr><th>Task</th><th>Difficulty</th><th>F2P</th><th>P2P</th><th>Nop</th><th>Oracle</th><th>Harbor nop</th><th>Harbor oracle</th><th>Mutation</th><th>Upstream</th><th>Verdict</th></tr>' +
  t.map(x => `<tr><td><code>${{esc(x.task_id)}}</code><div class="muted">${{esc(x.title)}}</div></td><td>${{esc(x.difficulty)}}</td><td>${{esc(x.fail_to_pass)}}</td><td>${{esc(x.pass_to_pass)}}</td>
  <td>${{r(x.gauntlet_nop)}}</td><td>${{r(x.gauntlet_oracle)}}</td><td>${{(x.harbor_nop||[]).map(r).join(', ')||'–'}}</td><td>${{(x.harbor_oracle||[]).map(r).join(', ')||'–'}}</td>
  <td><div class="bar"><i style="width:${{Math.round(100*(x.mutation_score||0))}}%"></i></div><span class="muted">${{x.mutation_score==null?'–':Math.round(100*x.mutation_score)+'% ('+x.killed+'/'+x.mutants+')'}}</span></td>
  <td>${{x.upstream_probe ? esc(x.upstream_probe.passed_upstream+'/'+x.upstream_probe.fail_to_pass+' F2P pass on main') : '–'}}</td>
  <td>${{pill(x.verdict,'accepted')}}</td></tr>`).join('');
const names = [...new Set(t.flatMap(x => Object.keys(x.gates)))];
document.getElementById('gates').innerHTML = '<tr><th>Task</th>' + names.map(n => `<th>${{esc(n)}}</th>`).join('') + '</tr>' +
  t.map(x => `<tr><td><code>${{esc(x.task_id)}}</code></td>` + names.map(n => `<td>${{pill(x.gates[n]||'–','pass')}}</td>`).join('') + '</tr>').join('');
document.getElementById('variation').innerHTML = '<tr><th>Task</th><th>Subsystem</th><th>Change kind</th><th>Interaction</th><th>Rule type</th><th>Requirements</th></tr>' +
  t.map(x => `<tr><td><code>${{esc(x.task_id)}}</code></td><td>${{esc(x.taxonomy.subsystem)}}</td><td>${{esc(x.taxonomy.change_kind)}}</td><td>${{esc(x.taxonomy.interaction)}}</td><td>${{esc(x.taxonomy.rule_type)}}</td><td>${{esc(x.requirements)}}</td></tr>`).join('');
</script></body></html>
"""


def build_report(profile: Profile, blueprints_root: Path, tasks_root: Path, evidence_root: Path) -> dict[str, str]:
    data = collect(profile, blueprints_root, tasks_root, evidence_root)
    out_dir = evidence_root
    write_json(out_dir / "summary.json", data)
    md = out_dir / "REPORT.md"
    write_text(md, render_markdown(data))
    page = out_dir / "dashboard.html"
    write_text(page, render_html(data))
    return {"markdown": str(md), "html": str(page), "json": str(out_dir / "summary.json")}
