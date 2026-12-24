.DEFAULT_GOAL := help
.PHONY: help setup password start check history cases season chips news news-case image
PY := engine/.venv/bin/python

help: ## Show this list
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

setup: ## Install everything Gaffer needs
	npm ci --ignore-scripts
	uv sync --project engine --locked

password: ## Set the password for the site
	@node server/set-password.ts

start: ## Build the page and run Gaffer
	npx vite build web --logLevel warn
	@node --env-file-if-exists=.env server/main.ts

check: history ## Run every check. Needs no API key
	@$(MAKE) --no-print-directory -j4 types node engine cases

.PHONY: types node engine
types:
	@npx tsc -p . && npx vite build web --logLevel warn
node:
	@node --test --test-reporter=dot 'server/test/*.test.ts'
engine:
	@cd engine && .venv/bin/python -m pytest -q -n 2 --no-header
cases:
	@$(PY) evals/check.py

history: ## Download past seasons, once, for the checks
	@python3 tools/fetch_history.py

season: ## Replay three past seasons and compare the points. Takes about 40 minutes
	$(PY) evals/season.py

chips: ## Work out again what a held chip is worth. Takes about 10 minutes
	$(PY) evals/season.py --chips

news: ## Compare Claude's reading of the news with FPL's flags. Needs an API key; MODELS="a b" compares models
	@node --env-file-if-exists=.env evals/news.ts $(MODELS)
	@$(PY) evals/news.py

news-case: ## Add a finished gameweek to those cases: make news-case GW=17. Needs an API key
	$(PY) evals/news.py --case $(GW)
	@node --env-file-if-exists=.env evals/news.ts --find $(GW)

image: ## Build the container
	docker build -t gaffer .
