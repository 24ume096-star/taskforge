PROFILE ?= configs/click.toml
PYTHON  ?= python3
VENV    ?= .venv
TF      := $(VENV)/bin/taskforge

.PHONY: setup test doctor baseline build harbor report reproduce generate generate-nebius clean

setup:            ## create the virtualenv and install TaskForge + Harbor
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install -q -e ".[harbor,dev]"

test:             ## TaskForge's own test suite (includes a replayed generation run)
	$(VENV)/bin/python -m pytest -q tests

doctor:
	$(TF) doctor

baseline:         ## verify the base commit and build the pass_to_pass inventory (Docker)
	$(TF) baseline --profile $(PROFILE) --backend docker

build:            ## run the validation gauntlet and write Harbor task packages
	$(TF) build --profile $(PROFILE) --backend docker

harbor:           ## real `harbor run` nop/oracle + `harbor lint` for every task
	$(TF) harbor-check --profile $(PROFILE)

report:
	$(TF) report --profile $(PROFILE)

reproduce: setup test baseline build harbor report   ## everything, from committed blueprints

generate:         ## generate new tasks with a live model (needs ANTHROPIC_API_KEY)
	$(TF) run --profile $(PROFILE) --llm anthropic --select 5

generate-nebius:  ## same with DeepSeek V4.1 Flash on Nebius (needs NEBIUS_API_KEY)
	$(TF) run --profile $(PROFILE) --llm nebius --select 2

clean:
	rm -rf .taskforge
