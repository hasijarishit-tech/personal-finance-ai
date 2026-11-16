.PHONY: setup sample backend frontend dev test build serve

PY := .venv/bin/python

setup:           ## create venv, install backend + frontend deps, generate the sample data
	python3 -m venv .venv
	$(PY) -m pip install -q -r backend/requirements.txt
	cd frontend && npm install --no-audit --no-fund
	$(PY) data/generate_sample.py

sample:          ## regenerate data/sample_transactions.csv
	$(PY) data/generate_sample.py

backend:         ## API on http://localhost:8000 (docs at /docs)
	cd backend && ../$(PY) -m uvicorn app.main:app --reload --port 8000

frontend:        ## UI on http://localhost:5173
	cd frontend && npm run dev

test:
	cd backend && ../$(PY) -m pytest -q

build:           ## production build of the UI (served by the API when present)
	cd frontend && npm run build

serve: build     ## single-process app on http://localhost:8000
	cd backend && ../$(PY) -m uvicorn app.main:app --port 8000
