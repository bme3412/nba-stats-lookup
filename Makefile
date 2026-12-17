.PHONY: etl download build nightly test validate metrics ask api web evals

etl: download build

download:
	uv run python -m src.etl.download

build:
	uv run python -m src.etl.load

nightly:
	uv run python -m src.etl.nightly

validate:
	uv run python -c "from src.etl.load import validate, ALL_SEASONS; print(validate(ALL_SEASONS).to_string(index=False))"

test:
	uv run pytest -q

metrics:
	uv run python -m src.metrics.sanity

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
