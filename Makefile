.PHONY: etl download build awards nightly test validate metrics pages ask api web evals deploy-data publish questions

etl: download build

download:
	uv run python -m src.etl.download

build:
	uv run python -m src.etl.load

awards:
	uv run python -m src.etl.awards

nightly:
	uv run python -m src.etl.nightly

validate:
	uv run python -c "from src.etl.load import validate, ALL_SEASONS; print(validate(ALL_SEASONS).to_string(index=False))"

test:
	uv run pytest -q

metrics:
	uv run python -m src.metrics.sanity

# Rebuild the question pages (/q/<slug>) from pages.yaml into data/pages/ (no API calls)
pages:
	uv run python -m src.pages.build

# make ask Q="Which team has the best net rating?"   (no Q = interactive)
ask:
	uv run python -m src.agent.cli $(if $(Q),"$(Q)",-i)

# Backend for the UI on 127.0.0.1:8000 (personal use: localhost only, no auth)
api:
	uv run uvicorn src.api.server:app --host 127.0.0.1 --port 8000

# Next.js UI on localhost:3000 (run `make api` too)
web:
	cd web && npm run dev

# Run the agent eval set (one agent run per case: costs API calls). ONLY="id id" for a subset.
evals:
	uv run python -m evals.run $(if $(ONLY),--only $(ONLY),)

# Upload data/warehouse.duckdb and data/pages/ to the server and restart its API (deploy/README.md)
#   make deploy-data HOST=root@203.0.113.5
deploy-data:
	deploy/push_data.sh $(HOST)

# Nightly update and question pages here, then upload: make publish HOST=root@203.0.113.5
publish: nightly pages deploy-data

# Questions visitors asked on the live site: make questions HOST=root@203.0.113.5 [N=50] [ANSWERS=1]
questions:
	@N="$(N)" ANSWERS="$(ANSWERS)" deploy/questions.sh $(HOST)
