# Enterprise Multi-Tenant AI Agent System

## 🏗️ Architecture Overview

A production-ready, enterprise-grade multi-tenant AI agent orchestration platform with NATS JetStream, multiple AI providers, RAG, MCP protocol, and FSM-based agent coordination.

### Core Features

- **Multi-Tenant UUID-based Isolation**: Complete tenant separation with UUID-based resource partitioning
- **Multi-Agent System**: 5 specialized agents with FSM-based orchestration
- **NATS JetStream**: Durable message streaming, event sourcing, agent handoff with retries
- **Multi-Provider LLM Support**: OpenAI, Anthropic, Google, NVIDIA, OpenRouter, DeepSeek, Ollama, LM Studio, KServe
- **3-Tier Memory System**: Conversational, Sequential, Long-term
- **RAG Pipeline**: Vector search with ChromaDB, document chunking, retrieval
- **MCP Protocol**: Model Context Protocol server/client implementation
- **AgentSkills.io Spec**: Standardized skill definition and execution
- **Comprehensive Observability**: Prometheus metrics, structured logging, distributed tracing
- **Token Accounting**: Per-tenant, per-agent, per-model tracking

---

## 📁 Project Structure

```
ai-stack-project/
├── backend/                    # Core backend services
│   ├── agents/                # Agent implementations
│   │   ├── communication/     # User-facing chat agent
│   │   ├── planner/          # Skill selection & planning
│   │   ├── orchestrator/     # FSM & agent coordination
│   │   ├── execution/        # Task execution agent
│   │   ├── evaluation/       # Feedback & quality control
│   │   └── troubleshooter/   # Escalation & error recovery
│   ├── context/              # Context management
│   │   ├── memory/           # 3-tier memory system
│   │   ├── cache/            # Redis-based caching
│   │   └── rag/              # RAG pipeline
│   ├── plans/                # Plan templates & storage
│   ├── prompts/              # Prompt templates
│   ├── skills/               # AgentSkills.io implementations
│   ├── core/                 # Core infrastructure
│   │   ├── nats/            # NATS JetStream client
│   │   ├── fsm/             # State machine implementation
│   │   ├── llm/             # LLM adapters
│   │   └── observability/   # Logging, metrics, tracing
│   ├── api/                  # FastAPI REST endpoints
│   ├── tools/                # Agent tools (bash, file ops, etc.)
│   ├── workflows/            # Workflow definitions
│   └── workspace/            # Sandboxed execution environment
├── frontend/                  # Web UI
│   ├── mcp-client/           # MCP chat interface
│   ├── admin/                # Admin dashboard
│   └── components/           # Shared UI components
├── infrastructure/            # Infrastructure as code
│   ├── docker/               # Docker configurations
│   ├── k8s/                  # Kubernetes manifests (future)
│   └── terraform/            # Cloud provisioning (future)
├── docs/                      # Documentation
│   ├── architecture/         # Architecture decision records
│   ├── api/                  # API documentation
│   └── deployment/           # Deployment guides
└── tests/                     # Test suites
    ├── unit/
    ├── integration/
    └── e2e/
```

---

## 🤖 Agent Architecture

### Agent Roles

1. **Communication Agent**
   - User interaction and chat interface
   - Natural language understanding
   - Context extraction from user queries
   - Multi-turn conversation management

2. **Planner Agent**
   - Analyzes user requests
   - Selects appropriate skills from skill registry
   - Creates Plan.md and tasklist.json
   - Decomposes complex tasks into subtasks

3. **Orchestrator Agent**
   - FSM-based state management
   - Triggers execution agents via NATS
   - Manages task queue and priorities
   - Updates tasklist.json progress
   - Handles retries and error recovery

4. **Execution Agent**
   - Executes individual tasks
   - Invokes tools and skills
   - Sandboxed code execution
   - Streams results back via NATS

5. **Evaluation Agent**
   - Quality assurance on execution results
   - Provides feedback to orchestrator
   - Triggers re-execution if needed
   - Learns from failures

6. **Troubleshooter Agent**
   - Escalation after multiple failures
   - Root cause analysis
   - Suggests alternative approaches
   - Human-in-the-loop escalation

### Agent FSM States

```
IDLE → ASSIGNED → EXECUTING → COMPLETED
                  ↓
              BLOCKED → RETRY → EXECUTING
                  ↓
              FAILED → ESCALATED
```

---

## 🔧 Technology Stack

### Core Infrastructure
- **Message Broker**: NATS JetStream 2.10+
- **API Framework**: FastAPI 0.109+
- **Database**: PostgreSQL 16+ with pgvector
- **Cache**: Redis 7.2+
- **Vector Store**: ChromaDB 0.4+
- **Object Storage**: MinIO
- **Reverse Proxy**: NGINX

### AI/ML
- **LLM Providers**: OpenAI, Anthropic, Google Gemini, NVIDIA, OpenRouter, DeepSeek
- **Local LLM**: Ollama, LM Studio, KServe
- **Embeddings**: Cohere, OpenAI, sentence-transformers
- **Vector Search**: ChromaDB with HNSW index

### Observability
- **Metrics**: Prometheus + Grafana
- **Logging**: Structured JSON logs (stdout)
- **Tracing**: OpenTelemetry
- **Health Checks**: FastAPI health endpoints

### Frontend
- **Framework**: React + Vite + TypeScript
- **UI Library**: Terrarium HTML/CSS or Shadcn
- **State Management**: Zustand or Jotai
- **MCP Client**: Custom WebSocket implementation

---

## 🚀 Quick Start

### Prerequisites

- Docker 24+ and Docker Compose 2.20+
- Python 3.11+
- Node.js 20+ (for frontend)
- NATS CLI (optional, for debugging)

### Installation

```bash
# Clone repository
git clone <repo-url>
cd ai-stack-project

# Copy environment template
cp .env.example .env

# Configure your LLM API keys in .env
nano .env

# Start infrastructure services
docker-compose up -d postgres redis nats minio chromadb nginx

# Initialize database
cd backend
python -m core.db.init_db

# Start backend services
uvicorn api.main:app --reload --port 8000

# Start frontend (separate terminal)
cd frontend
npm install
npm run dev
```

### Access Points

- **Frontend UI**: http://localhost:5173
- **API Docs**: http://localhost:8000/docs
- **NATS Monitoring**: http://localhost:8222
- **MinIO Console**: http://localhost:9001
- **Prometheus**: http://localhost:9090
- **Grafana**: http://localhost:3000

---

## 🔒 Security Hardening

### Network Security
- ✅ NATS authentication enabled (username/password + JWT)
- ✅ TLS enabled for all external connections
- ✅ Firewall default deny policy
- ✅ Internal services on private network only

### Application Security
- ✅ Non-root Docker containers
- ✅ Secrets managed via environment variables (not committed)
- ✅ API rate limiting per tenant
- ✅ Input validation and sanitization
- ✅ SQL injection prevention (parameterized queries)
- ✅ XSS protection in frontend

### Data Security
- ✅ Tenant data isolation via UUID
- ✅ Row-level security in PostgreSQL
- ✅ Encrypted data at rest (MinIO, database)
- ✅ Audit logging (append-only)

---

## 📊 Observability

### Metrics Collected

- **LLM Metrics**: Latency histogram, token count, cost per request
- **Agent Metrics**: Task completion time, retry count, error rate
- **NATS Metrics**: Message throughput, queue depth, consumer lag
- **Database Metrics**: Query latency, connection pool usage
- **API Metrics**: Request rate, error rate, latency percentiles

### Logging Strategy

All logs are JSON-structured with:
- `timestamp`: ISO8601 format
- `level`: DEBUG, INFO, WARNING, ERROR, CRITICAL
- `tenant_id`: UUID
- `correlation_id`: Request tracing ID
- `agent_type`: Which agent produced the log
- `message`: Human-readable message
- `context`: Additional structured data

### Health Checks

- `/health`: Liveness probe
- `/health/ready`: Readiness probe (checks DB, NATS, Redis)
- `/metrics`: Prometheus metrics endpoint

---

## 🧪 Testing Strategy

### Test Pyramid

1. **Unit Tests** (70%): Individual functions, pure logic
2. **Integration Tests** (20%): Agent interactions, database operations
3. **E2E Tests** (10%): Full user workflows

```bash
# Run all tests
pytest tests/

# Run with coverage
pytest --cov=backend --cov-report=html tests/

# Run specific test suite
pytest tests/unit/agents/test_planner.py
```

---

## 🔄 CI/CD Pipeline

### GitHub Actions Workflow

1. **Lint**: Ruff + Black (Python), ESLint (TypeScript)
2. **Type Check**: mypy (Python), tsc (TypeScript)
3. **Test**: pytest with coverage
4. **Security Scan**: Bandit, Safety, npm audit
5. **Build**: Docker images
6. **Deploy**: Staging → Production (manual approval)

---

## 📈 Scalability Considerations

### Horizontal Scaling

- **Agents**: Stateless, scale via replicas with shared NATS queue
- **API**: Load balanced via NGINX, scale replicas
- **Database**: Read replicas for SELECT queries
- **NATS**: Clustered mode for HA

### Vertical Scaling

- **LLM Inference**: GPU allocation for local models
- **Vector Search**: ChromaDB memory limits
- **Database**: Connection pooling (pgBouncer)

### Failure Domains

Keep separate:
- LLM runtime (separate container/VM)
- Orchestrator (stateless, multi-replica)
- Database (managed service or dedicated host)
- Cache (Redis cluster)
- Message broker (NATS cluster)

**DO NOT** colocate all services in production.

---

## 📚 Documentation

- [Architecture Decision Records](docs/architecture/)
- [API Reference](docs/api/)
- [Deployment Guide](docs/deployment/)
- [Agent Development Guide](docs/agents/)
- [Skill Development Guide](docs/skills/)
- [Troubleshooting Guide](docs/troubleshooting/)

---

## 🤝 Contributing

Please read [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.

---

## 📄 License

[MIT License](LICENSE)

---

## 🆘 Support

- **Issues**: GitHub Issues
- **Discussions**: GitHub Discussions
- **Email**: support@example.com

---

**Version**: 1.0.0  
**Last Updated**: 2025-02-11
