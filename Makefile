.PHONY: etl download build nightly test validate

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
