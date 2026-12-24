.DEFAULT_GOAL := help
.PHONY: help setup password start check history cases season chips news news-case image test-storage ready plan deploy open logs cost backup restore destroy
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

test-storage: ## Test the Azure storage code against an emulator in Docker
	@docker run --rm -d --name gaffer-azurite -p 127.0.0.1:10010:10000 mcr.microsoft.com/azure-storage/azurite azurite-blob --blobHost 0.0.0.0 --skipApiVersionCheck >/dev/null
	@sleep 2; GAFFER_TEST_BLOB=http://127.0.0.1:10010 node --test server/test/storage.test.ts; result=$$?; docker stop gaffer-azurite >/dev/null; exit $$result

# --- Azure

TF := terraform -chdir=infra
STATE := $(HOME)/.config/gaffer/terraform.tfstate
REPOSITORY := chrisxrobinson/gaffer
COMMIT = $(shell git rev-parse HEAD)
STORAGE = $$($(TF) output -raw storage_account)
setting = $(shell sed -n 's/^$(1)=//p' .env 2>/dev/null)

ready plan deploy destroy: export TF_VAR_subscription_id = $(shell az account show --query id -o tsv 2>/dev/null)
ready plan deploy destroy: export TF_VAR_password_hash = $(call setting,GAFFER_PASSWORD_HASH)
ready plan deploy destroy: export TF_VAR_anthropic_api_key = $(call setting,ANTHROPIC_API_KEY)
ready plan deploy destroy: export TF_VAR_image = ghcr.io/$(REPOSITORY):$(COMMIT)

ready:
	@test -n "$$TF_VAR_subscription_id" || { echo "Sign in first: az login"; exit 1; }
	@test -n "$$TF_VAR_password_hash" || { echo "Set a password first: make password"; exit 1; }
	@test -n "$$TF_VAR_anthropic_api_key" || { echo "Put ANTHROPIC_API_KEY in .env first"; exit 1; }
	@mkdir -p -m 700 $(dir $(STATE)) && umask 077 && $(TF) init -input=false -backend-config=path=$(STATE) >/dev/null

plan: ready ## Show what a deployment to Azure would change, without changing it
	@$(TF) plan -input=false

deploy: ready ## Put this commit on Azure, after asking. It must be on main, with its image built
	@token=$$(curl -s "https://ghcr.io/token?scope=repository:$(REPOSITORY):pull" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p'); \
	curl -sf -o /dev/null -H "Authorization: Bearer $$token" -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json" \
		https://ghcr.io/v2/$(REPOSITORY)/manifests/$(COMMIT) || { echo "There is no public image of $(COMMIT). See Put it on Azure in the README."; exit 1; }
	@for p in App Storage ManagedIdentity; do az provider register --namespace Microsoft.$$p --wait --only-show-errors || exit 1; done
	@umask 077 && $(TF) apply
	@echo "Next: make open"

open: ## Open the site on Azure
	@open $$($(TF) output -raw url)

logs: ## Show the site's recent output
	@az containerapp logs show --name gaffer --resource-group gaffer --tail 100 --format text --only-show-errors

cost: ## Show what Azure has cost this month, by service
	@az rest --only-show-errors --method post \
		--url "https://management.azure.com/subscriptions/{subscriptionId}/resourceGroups/gaffer/providers/Microsoft.CostManagement/query?api-version=2023-11-01" \
		--body '{"type":"ActualCost","timeframe":"MonthToDate","dataset":{"granularity":"None","aggregation":{"total":{"name":"Cost","function":"Sum"}},"grouping":[{"type":"Dimension","name":"ServiceName"}]}}' \
		--query 'properties.rows' -o tsv

backup: ## Copy everything from Azure into a new folder in var/backup
	@to=var/backup/$$(date +%Y-%m-%d-%H%M%S) && mkdir -p $$to && \
	az storage blob download-batch --auth-mode login --account-name $(STORAGE) --source data --destination $$to --only-show-errors >/dev/null && \
	echo "Copied $$(find $$to -type f | wc -l | tr -d ' ') files to $$to"

restore: ## Copy a folder to Azure, replacing files of the same name: make restore FROM=var/data
	@test -d "$(FROM)" || { echo "Say which folder: make restore FROM=var/backup/..."; exit 1; }
	@az storage blob upload-batch --auth-mode login --account-name $(STORAGE) --source "$(FROM)" --destination data --overwrite --only-show-errors >/dev/null
	@echo "Copied. Sessions already open may need the page reloading"

destroy: ready backup ## Copy everything to this computer, then delete it all in Azure, after asking
	@$(TF) destroy
