.PHONY: setup dev api web test lint seed sandbox-test docker eval eval-live deploy

PY ?= python3
VENV = .venv
BIN = $(VENV)/bin

setup:            ## install backend, sandbox and web dependencies
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -r backend/requirements-dev.txt -r sandbox/collectx/requirements.txt
	cd frontend && npm install
	cd sandbox/collectx && ../../$(BIN)/python -m collectx.seed

api:              ## run the API on :8000 (reloads on change)
	cd backend && ../$(BIN)/uvicorn app.main:app --reload --port 8000

web:              ## run the web app on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

seed:             ## wipe and reseed the platform database
	cd backend && ../$(BIN)/python -m app.seed --reset

test:             ## platform tests + sandbox tests
	cd backend && ../$(BIN)/python -m pytest -q
	cd sandbox/collectx && ../../$(BIN)/python -m pytest -q

lint:
	cd backend && ../$(BIN)/ruff check app tests evals
	cd frontend && npx tsc -b

docker:           ## build and run the production image
	docker compose up --build

eval:             ## scripted eval run (no key): harness + platform regression check
	cd backend && ../$(BIN)/python -m evals run

eval-live:        ## all 25 scenarios on Gemini; rewrites docs/EVAL_RESULTS.md
	cd backend && ../$(BIN)/python -m evals run --mode live --report

deploy:           ## deploy to Azure (needs az login and GEMINI_API_KEY)
	./deploy/azure/deploy.sh
