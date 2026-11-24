# Enterprise AI Stack - Makefile
# Convenient commands for development and deployment

.PHONY: help setup start stop restart logs clean test build deploy

help: ## Show this help message
	@echo "Enterprise AI Stack - Available Commands:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

setup: ## Initial project setup
	@echo "🚀 Setting up project..."
	cp -n .env.example .env || true
	@echo "📝 Please edit .env with your configuration"
	@echo "✅ Setup complete!"

start: ## Start all services
	@echo "🚀 Starting services..."
	docker-compose up -d
	@echo "✅ Services started!"
	@echo "   API: http://localhost:8000/docs"
	@echo "   NATS Monitor: http://localhost:8222"
	@echo "   Grafana: http://localhost:3000"

stop: ## Stop all services
	@echo "🛑 Stopping services..."
	docker-compose down
	@echo "✅ Services stopped!"

restart: stop start ## Restart all services

logs: ## View logs (all services)
	docker-compose logs -f

logs-backend: ## View backend logs only
	docker-compose logs -f backend

logs-nats: ## View NATS logs only
	docker-compose logs -f nats

status: ## Show service status
	docker-compose ps

shell-backend: ## Open shell in backend container
	docker-compose exec backend bash

shell-postgres: ## Open PostgreSQL shell
	docker-compose exec postgres psql -U aistack_user -d aistack

clean: ## Remove all containers and volumes (DESTRUCTIVE)
	@echo "⚠️  WARNING: This will delete all data!"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		docker-compose down -v; \
		echo "✅ Cleanup complete!"; \
	else \
		echo "❌ Cleanup cancelled"; \
	fi

build: ## Rebuild all containers
	docker-compose build --no-cache

build-backend: ## Rebuild backend only
	docker-compose build --no-cache backend

test: ## Run tests
	docker-compose exec backend pytest tests/ -v

test-coverage: ## Run tests with coverage
	docker-compose exec backend pytest tests/ --cov=backend --cov-report=html

lint: ## Run code linters
	docker-compose exec backend ruff check backend/
	docker-compose exec backend black --check backend/
	docker-compose exec backend mypy backend/

format: ## Format code
	docker-compose exec backend black backend/
	docker-compose exec backend ruff check --fix backend/

init-db: ## Initialize database
	docker-compose exec backend alembic upgrade head
	@echo "✅ Database initialized!"

backup-db: ## Backup database
	@mkdir -p backups
	docker-compose exec postgres pg_dump -U aistack_user aistack > backups/backup_$$(date +%Y%m%d_%H%M%S).sql
	@echo "✅ Database backed up!"

restore-db: ## Restore database (requires BACKUP_FILE variable)
	@test -n "$(BACKUP_FILE)" || (echo "❌ BACKUP_FILE not set"; exit 1)
	docker-compose exec -T postgres psql -U aistack_user aistack < $(BACKUP_FILE)
	@echo "✅ Database restored!"

nats-info: ## Show NATS stream information
	docker-compose exec nats nats stream ls
	docker-compose exec nats nats stream info AI_STACK || true

metrics: ## Open Prometheus metrics
	@echo "Opening Prometheus at http://localhost:9090"
	@open http://localhost:9090 2>/dev/null || xdg-open http://localhost:9090 2>/dev/null || echo "Please open http://localhost:9090"

dashboard: ## Open Grafana dashboard
	@echo "Opening Grafana at http://localhost:3000"
	@echo "Default credentials: admin / changeme_grafana"
	@open http://localhost:3000 2>/dev/null || xdg-open http://localhost:3000 2>/dev/null || echo "Please open http://localhost:3000"

docs: ## Open API documentation
	@echo "Opening API docs at http://localhost:8000/docs"
	@open http://localhost:8000/docs 2>/dev/null || xdg-open http://localhost:8000/docs 2>/dev/null || echo "Please open http://localhost:8000/docs"

health: ## Check service health
	@echo "🏥 Checking service health..."
	@curl -s http://localhost:8000/health | python -m json.tool
	@echo ""

install-deps-backend: ## Install backend Python dependencies locally
	cd backend && pip install -r requirements.txt

install-deps-frontend: ## Install frontend Node dependencies
	cd frontend && npm install

dev-backend: ## Run backend in development mode (without Docker)
	cd backend && uvicorn api.main:app --reload --port 8000

dev-frontend: ## Run frontend in development mode
	cd frontend && npm run dev

deploy-staging: ## Deploy to staging environment
	@echo "🚀 Deploying to staging..."
	# Add your deployment commands here

deploy-production: ## Deploy to production environment
	@echo "🚀 Deploying to production..."
	@echo "⚠️  Make sure you've reviewed all changes!"
	# Add your deployment commands here
