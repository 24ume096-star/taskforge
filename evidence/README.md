# Validation evidence

Everything here is produced by the pipeline (`taskforge baseline`, `build`,
`harbor-check`, `report`). Rerunning those commands regenerates all of it,
except `click/HARDENING.md`, which is a hand-written log of the
interventions. Two further folders are kept as produced: the recorded live
generation run and an independent re-validation on a Windows laptop.

| File | Produced by | Content |
|---|---|---|
| `REPORT.md` | `taskforge report` | validation matrix, gate table, task variation analysis, surviving mutants |
| `dashboard.html` | `taskforge report` | the same data as a self-contained page |
| `summary.json` | `taskforge report` | machine-readable summary |
| `click/baseline.json` | `taskforge baseline` | base-commit proof: 3 Docker runs (`--network none`), per-run counts, the pass_to_pass inventory |
| `click/<task>/validation.json` | `taskforge build` | all 14 gates with status, detail and data; grader summaries of every nop/oracle/rerun; the F2P list; package hash |
| `click/<task>/mutation.json` | `taskforge build` | every mutant: location, operator, original → replacement, killed/survived, killing tests |
| `click/<task>/nop.log`, `oracle.log` | `taskforge build` | verifier output of the packaged task in Docker |
| `click/<task>/harbor.json` | `taskforge harbor-check` | real `harbor run` nop/oracle trials (reward, exceptions, verifier output) and `harbor lint` |
| `click/<task>/harbor/<agent>/` | `taskforge harbor-check` | Harbor's own `trial-result.json`, `reward.txt`, `test-stdout.txt` |
| `click/HARDENING.md` | by hand | failure cases found by the gates and how each was fixed |
| `click/live-run-nebius/` | `taskforge run --llm nebius` | the fully automatic DeepSeek V4.1 Flash run that generated `click-truecolor-style-support` and `click-choice-completion-descriptions`: every model call (`llm/NNN-<stage>.json`: prompt, response, token usage, duration), `proposals.json`, `selection.json`, `generation-log.json` (stage by stage, including the test repair), `repo_map.json`. No API key is stored. Replaying it (README, *Generating new tasks automatically*) regenerates both blueprints byte-for-byte |
| `laptop-wsl2/` | `taskforge build` + `harbor-check` + `report` on the author's laptop | independent reproduction on Windows (WSL2, Ubuntu) with Docker Desktop and the real `ubuntu:24.04` image from Docker Hub: all 7 tasks accepted, Harbor nop 0.0 / oracle 1.0, lint clean. It predates the one-sentence instruction fix in `click-truecolor-style-support` and the new probe in the novelty gate; the other six packages have the same SHA-256 as the ones built here |
