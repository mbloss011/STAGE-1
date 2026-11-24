# Enterprise AI Stack - Deployment Guide

## Quick Start - Local Development

### 1. Prerequisites Installation

```bash
# Install Docker & Docker Compose
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER

# Install Python 3.11+
sudo apt update
sudo apt install python3.11 python3.11-venv python3-pip

# Install Node.js 20+
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
```

### 2. Clone and Configure

```bash
# Clone repository
git clone <repository-url>
cd ai-stack-project

# Create environment file
cp .env.example .env

# Edit with your API keys
nano .env
```

**CRITICAL**: Configure these minimum values in `.env`:
- `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`
- `NATS_AUTH_TOKEN`
- `JWT_SECRET_KEY`

### 3. Start Infrastructure

```bash
# Start all services
docker-compose up -d

# Check service health
docker-compose ps

# View logs
docker-compose logs -f
```

### 4. Initialize Database

```bash
# Enter backend container
docker-compose exec backend bash

# Run migrations
alembic upgrade head

# Create initial tenant (optional)
python -m scripts.create_tenant --name "Demo Tenant"
```

### 5. Access Applications

- **Frontend**: http://localhost:5173
- **API Docs**: http://localhost:8000/docs
- **Grafana**: http://localhost:3000 (admin/changeme_grafana)
- **NATS Monitor**: http://localhost:8222
- **MinIO Console**: http://localhost:9001

---

## Production Deployment

### Security Hardening Checklist

#### Before Production

- [ ] Change ALL default passwords in `.env`
- [ ] Generate strong JWT secret: `openssl rand -hex 64`
- [ ] Enable TLS/SSL certificates
- [ ] Set `DEBUG=false`
- [ ] Configure firewall rules
- [ ] Enable non-root Docker containers
- [ ] Rotate secrets every 90 days
- [ ] Configure backup strategy
- [ ] Set up monitoring alerts

#### Network Security

```bash
# Enable NATS TLS
NATS_TLS_CERT=/path/to/cert.pem
NATS_TLS_KEY=/path/to/key.pem
NATS_TLS_CA=/path/to/ca.pem

# Enable PostgreSQL SSL
POSTGRES_SSL_MODE=require
POSTGRES_SSL_CERT=/path/to/client-cert.pem
POSTGRES_SSL_KEY=/path/to/client-key.pem
POSTGRES_SSL_ROOT_CERT=/path/to/root.crt
```

#### Resource Limits

Edit `docker-compose.yml` for production:

```yaml
deploy:
  resources:
    limits:
      cpus: '4'
      memory: 8G
    reservations:
      cpus: '2'
      memory: 4G
```

### Database Backup

```bash
# Automated daily backups
0 2 * * * /app/scripts/backup-postgres.sh

# Manual backup
docker-compose exec postgres pg_dump -U aistack_user aistack > backup.sql

# Restore
docker-compose exec -T postgres psql -U aistack_user aistack < backup.sql
```

### Monitoring Setup

1. **Access Grafana**: http://your-domain:3000
2. **Add Prometheus datasource**: http://prometheus:9090
3. **Import dashboards**: `infrastructure/docker/grafana/dashboards/*.json`
4. **Configure alerts**: Set up PagerDuty/Slack webhooks

---

## Kubernetes Deployment (Advanced)

```bash
# Apply namespace
kubectl apply -f infrastructure/k8s/namespace.yaml

# Deploy secrets
kubectl create secret generic ai-stack-secrets \
  --from-env-file=.env \
  -n ai-stack

# Deploy infrastructure
kubectl apply -f infrastructure/k8s/

# Check rollout
kubectl rollout status deployment/backend -n ai-stack
```

---

## Troubleshooting

### NATS Connection Issues

```bash
# Check NATS is running
docker-compose ps nats

# Test connection
docker-compose exec backend python -c "
import asyncio
from backend.core.nats.client import init_nats_client
asyncio.run(init_nats_client())
"
```

### Database Connection Issues

```bash
# Check PostgreSQL logs
docker-compose logs postgres | tail -50

# Test connection
docker-compose exec postgres psql -U aistack_user -d aistack -c "SELECT 1;"
```

### High Memory Usage

```bash
# Check container stats
docker stats

# Restart specific service
docker-compose restart chromadb
```

---

## Performance Tuning

### PostgreSQL

```sql
-- Increase connection pool
ALTER SYSTEM SET max_connections = 200;

-- Optimize query planner
ALTER SYSTEM SET shared_buffers = '2GB';
ALTER SYSTEM SET effective_cache_size = '6GB';
ALTER SYSTEM SET random_page_cost = 1.1;

SELECT pg_reload_conf();
```

### Redis

```bash
# Enable persistence
redis-cli CONFIG SET save "900 1 300 10"

# Increase memory limit
redis-cli CONFIG SET maxmemory 1gb
redis-cli CONFIG SET maxmemory-policy allkeys-lru
```

### NATS

```bash
# Increase file storage
nats stream edit AI_STACK --max-bytes 50GB

# Add stream replicas (HA)
nats stream edit AI_STACK --replicas 3
```

---

## Scaling Guide

### Horizontal Scaling

```bash
# Scale backend API
docker-compose up -d --scale backend=3

# Scale execution agents
docker-compose up -d --scale execution-agent=5
```

### Load Balancing

Update `infrastructure/docker/nginx/nginx.conf`:

```nginx
upstream backend {
    least_conn;
    server backend-1:8000;
    server backend-2:8000;
    server backend-3:8000;
}
```

---

## Migration Guide

### From v0.x to v1.0

```bash
# Backup database
./scripts/backup-all.sh

# Stop services
docker-compose down

# Pull latest code
git pull origin main

# Run migrations
docker-compose up -d postgres
docker-compose exec backend alembic upgrade head

# Restart all services
docker-compose up -d
```

---

## Support

- **Documentation**: `/docs/`
- **GitHub Issues**: https://github.com/yourorg/ai-stack/issues
- **Email**: devops@yourcompany.com
