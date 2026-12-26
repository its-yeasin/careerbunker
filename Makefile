.PHONY: help run api worker migrate test lint keys docker-up docker-down backup

help:
	@echo "make run        – API + web app + embedded worker on :8000"
	@echo "make api        – API only (reload)"
	@echo "make worker     – worker + scheduler"
	@echo "make migrate    – apply database migrations"
	@echo "make test       – run the backend test suite"
	@echo "make lint       – syntax-check backend and frontend"
	@echo "make keys       – generate SECRET_KEY / ENCRYPTION_KEY"
	@echo "make docker-up  – build & start the production stack"

run:
	./scripts/run.sh

api:
	cd backend && SERVE_FRONTEND=true python3 -m uvicorn app.main:app --reload --port 8000

worker:
	cd backend && python3 -m app.cli run-all

migrate:
	cd backend && python3 -m app.cli migrate

test:
	cd backend && python3 -m unittest discover -s tests

lint:
	cd backend && python3 -m compileall -q app tests
	for f in $$(find frontend/assets/js -name '*.js'); do node --input-type=module --check < $$f || exit 1; done

keys:
	cd backend && python3 -m app.cli generate-keys

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

backup:
	./scripts/backup.sh
