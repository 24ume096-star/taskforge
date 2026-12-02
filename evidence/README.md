# Validation evidence

Everything here is produced by the pipeline (`taskforge baseline`, `build`,
`harbor-check`, `report`). Rerunning those commands regenerates all of it,
except `click/HARDENING.md`, which is a hand-written log of the
interventions.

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
