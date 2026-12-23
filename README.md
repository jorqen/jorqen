# Matvey Sizov

**Backend Tech Lead · Go & Rust · Distributed Systems · AI Engineering**

Backend engineer and tech lead with 5+ years of commercial experience building high-load, fault-tolerant systems and the teams behind them. I own architecture end to end — from latency budgets and fencing/quorum-write mechanics to production observability, delivery and hiring.

## What I build

- **High-availability infrastructure** — own and develop the fleet HA MQTT broker on a Mochi MQTT fork in Go: ~5K msg/s in production (~500 vehicles), load-tested at 70K+ msg/s with p99 routing <50 ms (excluding network latency) under a target 99.9% SLO; Kubernetes Lease fencing, Redis WAL replication, idempotent WAL projection, mTLS and in-process OPA authorization.
- **Product and fintech backends** — payments, crypto-exchange flows, PostgreSQL query optimization (10–30 s down to <1 s), transactional outbox, idempotency, event-driven services with Kafka and NATS JetStream.
- **Rust crypto risk screening** — KYT/AML screening service in Rust (`tokio`, `actix-web`, `sqlx`) integrating SHARD, AMLCrypto and BitOK with per-provider Gradient2 concurrency windows and `FOR UPDATE SKIP LOCKED` lease recovery.
- **Platform engineering** — Kubernetes CRDs and Go operators (`controller-runtime`), Istio service mesh (fork maintenance, custom operator, 80% unit-test coverage), GitOps delivery with ArgoCD/Helm and Terraform.

## AI-first engineering

I design and run my own **multi-agent development harness**: scoped skills, role-based subagents, lifecycle hooks, verification gates (tests, typecheck, lint, schema and secret checks) and independent reviewer agents in clean contexts. I treat LLMs as an engineering system — measurable quality gates, structured outputs and code review — not as autocomplete.

## Tech stack

| Area | Technologies |
|---|---|
| Languages | **Go**, **Rust**, SQL, Python, Bash |
| APIs & Messaging | gRPC, REST, MQTT, Protocol Buffers, Apache Kafka, NATS JetStream, WebSocket |
| Data & Storage | PostgreSQL (MVCC, partitioning, `EXPLAIN ANALYZE`), Redis, ClickHouse, MySQL, MongoDB, MinIO |
| Platform & Delivery | Kubernetes, Docker, Istio, controller-runtime, Helm, ArgoCD, Flux CD, Terraform, Ansible, GitLab CI |
| Security & Reliability | mTLS, Open Policy Agent (Rego), HashiCorp Vault, JWT/JWKS, High Availability, Transactional Outbox |
| Observability & Quality | Prometheus, Grafana, OpenTelemetry, Loki, Tempo, pprof, k6, Testcontainers, Allure |
| AI Engineering | Multi-agent orchestration, MCP, LLM-as-a-judge, function calling, JSON Schema, prompt caching, ONNX Runtime |

## Selected work

- **[Multi-Agent Harness](https://github.com/jorqen/harness)** — public core of my agent workspace: role-based agents, scoped skills, lifecycle hooks and verification gates.
- **[OPA Resource Service](https://github.com/jorqen/opa-resource-service)** — Go authorization service with embedded OPA v1, `atomic.Pointer` query swaps and atomic Rego policy hot reload via `fsnotify`.
- **[StreamPlanner](https://github.com/jorqen/streamplanner)** — scheduled broadcast card automation for YouTube, VK Video and RUTUBE through a unified `LivePlatform` adapter protocol and OBS config sync.
- **[Volunteer Schedule Bot](https://github.com/jorqen/telegram_bot_schedules)** — open-source fork of a volunteer schedule bot (`aiogram 3`, SQLite) with my scheduling changes: min-cost max-flow role assignment, module decomposition of the bot core and new tests (two-way Telegram↔MAX mirroring is an upstream feature).

## Resume and contacts

- **Website & PDF resume:** [jorqen.link](https://jorqen.link) · [EN PDF](https://jorqen.link/en/Matvey_Sizov.pdf) · [RU PDF](https://jorqen.link/ru/Matvey_Sizov.pdf)
- **Telegram:** [@jorqen](https://t.me/jorqen) · **Email:** [matvey@jorqen.link](mailto:matvey@jorqen.link)
- **LinkedIn:** [linkedin.com/in/matveysizov](https://linkedin.com/in/matveysizov)

<details>
<summary><b>По-русски</b></summary>

Backend Tech Lead (Go/Rust), 5+ лет коммерческой backend-разработки. Строю высокодоступные распределённые системы и продуктовые сервисы: развиваю и владею HA MQTT-брокером автопарка электромобилей на базе форка Mochi MQTT (70K+ сообщений/с в нагрузочном тесте при p99 <50 мс без учёта сетевой задержки, целевой SLO 99,9%), платежи и криптобиржа, KYT/AML-скрининг на Rust, операторы Kubernetes и Istio. Веду две команды (4 инженера), занимаюсь архитектурой, код-ревью, наймом и поставкой релизов.

Разрабатываю AI-first: автор мультиагентного harness с ролевыми агентами, хуками, гейтами проверок и независимыми LLM-ревьюерами. Полное резюме и проекты — на сайте [jorqen.link](https://jorqen.link). Связаться: Telegram [@jorqen](https://t.me/jorqen) или [matvey@jorqen.link](mailto:matvey@jorqen.link).

</details>

---

<sub>Source of <a href="https://jorqen.link">jorqen.link</a> and the resume PDF/DOCX/TXT generator. Public source data: <a href="resume/resume.yaml">resume/resume.yaml</a>.</sub>
