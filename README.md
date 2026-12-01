# RepoLens

**Understand a codebase, trace an answer to its source, and see how the code changes over time.**

RepoLens indexes Java repositories from GitHub and provides semantic code search, cited repository Q&A, commit churn analytics, and file hotspot/co-change analysis. It combines a FastAPI backend, a Next.js dashboard, PostgreSQL/pgvector, and a Redis-backed ARQ ingestion worker.

## Live demo

- **Frontend:** [frontend-lemon-five-76.vercel.app](https://frontend-lemon-five-76.vercel.app/)
- **Backend API:** [personal-github-agent-api.onrender.com](https://personal-github-agent-api.onrender.com/)
- **Interactive API docs:** [Swagger UI](https://personal-github-agent-api.onrender.com/docs)

The frontend currently opens the configured repository dashboard. The API accepts GitHub repository URLs for onboarding; initial ingestion requires the ARQ worker to be running.

## What it does

- **Repository onboarding:** accepts GitHub repository URLs and queues an initial ingestion job.
- **Java code indexing:** extracts classes, methods, and other declarations with Tree-sitter; creates FastEmbed vectors and stores chunks and metadata in Neon PostgreSQL with pgvector.
- **Code Q&A:** plans semantic searches with Gemini, evaluates retrieved evidence, and returns answers with file paths and line ranges.
- **Incremental GitHub sync:** validates push webhooks and uses the before/after SHAs to update changed Java files while preserving vectors for unchanged files and removing deleted files.
- **Engineering analytics:** stores file-level commit changes and presents daily churn, frequently modified files, and files changed together.
- **Background processing:** uses Redis and ARQ for initial repository ingestion so API requests do not perform the full indexing job inline.

## Architecture

```mermaid
flowchart LR
    browser["Browser"] -->|Dashboard, chat, analytics| frontend["Next.js frontend<br/>Vercel"]
    frontend -->|REST API| api["FastAPI API<br/>Render"]

    subgraph onboarding["Initial repository onboarding"]
        api -->|POST /api/repos/ingest| redis["Upstash Redis<br/>ARQ job queue"]
        redis -->|Worker pulls job| worker["ARQ worker<br/>runs on developer Mac"]
        worker -->|Repository, commits, tree, Java file contents| gh["GitHub API"]
        worker -->|Commit file stats| polars["Polars churn DataFrame"]
        polars -->|UPSERT| filecommits[("Neon PostgreSQL<br/>file_commits")]
        worker -->|Java source| parser["Tree-sitter Java<br/>AST declarations"]
        parser --> docs["LlamaIndex documents"]
        docs --> embed["FastEmbed vectors"]
        embed -->|Store chunks + metadata| vectors[("Neon PostgreSQL<br/>pgvector: data_code_chunks")]
    end

    subgraph sync["GitHub push synchronization"]
        push["GitHub push event"] -->|Webhook| webhook["FastAPI webhook<br/>verify signature + record event"]
        webhook -->|Processes changed paths inline| compare["GitHub compare / commit details / file contents"]
        compare -->|Changed Java files| parser
        webhook --> events[("Neon PostgreSQL<br/>webhook_events")]
    end

    subgraph questions["Repository Q&A"]
        frontend -->|POST /api/repos/ask| api
        api -->|Plan searches, critique evidence, synthesize answer| gemini["Gemini API<br/>(Ollama for local setup)"]
        api -->|Embed each search query| queryembed["FastEmbed"]
        queryembed -->|Vector search| vectors
        vectors -->|Code chunks + source lines| api
        api -->|Read/write conversation history| messages[("Neon PostgreSQL<br/>chat_messages")]
        api -->|Cache thread history with TTL| chatcache["Upstash Redis"]
        chatcache -. "GET thread cache miss" .-> messages
        api -->|Answer + citations| frontend
    end

    subgraph analytics["Repository analytics"]
        frontend -->|GET churn / hotspots| api
        api -->|Aggregate commit history| filecommits
        api -->|Daily churn + file/co-change rankings| frontend
        frontend --> charts["Recharts"]
    end

    subgraph delivery["Build and deployment"]
        repo["GitHub repository"] --> actions["GitHub Actions<br/>backend + frontend checks"]
        actions -->|Build and publish backend image| ghcr["GitHub Container Registry"]
        ghcr -->|Optional deploy hook on default-branch push| api
        repo -->|Vercel Git integration| frontend
    end
```

The API and ARQ worker must share the same Neon and Redis settings. The ARQ worker currently runs on the developer's Mac; queued ingestion waits while that machine is asleep or the worker is stopped. Push webhooks are handled by the API inline rather than queued through ARQ. Churn processing with Polars and Java AST indexing with Tree-sitter are separate branches of initial ingestion. Render's free API may sleep after inactivity, so its first request after idle can take longer.

## Technology

| Area | Tools |
| --- | --- |
| Frontend | Next.js, React, TypeScript, Recharts |
| API | Python, FastAPI, asyncpg, SQLAlchemy |
| Parsing and retrieval | Tree-sitter Java, LlamaIndex, FastEmbed, PostgreSQL/pgvector |
| LLM | Gemini (deployed); Ollama can be used locally |
| Jobs and cache | Upstash Redis, ARQ |
| Deployment | Vercel, Render, Docker, GitHub Container Registry, GitHub Actions |

## Run locally

### 1. Prerequisites

- Python 3.12
- Node.js 22 and npm
- Neon PostgreSQL configured with the project's tables and pgvector support
- Upstash Redis
- GitHub token with read access to repositories to be indexed
- Gemini API key, or Ollama installed and running for local LLM use

### 2. Configure the backend

Create `.env` in the repository root. Keep secrets private and do not commit this file.

```dotenv
DATABASE_URL=postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require
WEBHOOK_SECRET=replace-with-a-random-secret
UPSTASH_REDIS_URL=rediss://default:PASSWORD@HOST:6379
GITHUB_TOKEN=github-token
FRONTEND_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
LLM_PROVIDER=gemini
GEMINI_API_KEY=gemini-api-key
GEMINI_MODEL=gemini-3.1-flash-lite
EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
```

For local Ollama, set `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, and `OLLAMA_MODEL=gemma3:4b`. A local Ollama server is not reachable from the deployed Render API.

### 3. Install and start the API

From the repository root:

```sh
python3.12 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API: <http://localhost:8000> · Swagger: <http://localhost:8000/docs>

### 4. Start the ingestion worker

In a second terminal, from the repository root:

```sh
source venv/bin/activate
venv/bin/arq app.workers.queue.WorkerSettings
```

Keep the worker running while ingestion jobs need to be processed. It connects to the same Redis and Neon instances as the API.

### 5. Start the frontend

Create `frontend/.env.local`:

```dotenv
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Then, from the repository root:

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open <http://localhost:3000>. Ensure `FRONTEND_ORIGINS` includes the frontend origin.

## Add a repository

With the API and ARQ worker running, submit a public GitHub repository URL in Swagger using `POST /api/repos/ingest`, or run:

```sh
curl -X POST http://localhost:8000/api/repos/ingest \
  -H 'Content-Type: application/json' \
  -d '{"repo_url":"https://github.com/OWNER/REPOSITORY"}'
```

The API returns `202 Accepted` with a job ID. Follow the worker terminal for completion. The worker fetches commit history, UPSERTs per-file churn into `public.file_commits`, and indexes Java source. Private repositories require a token with read access.

After ingestion, use the repository's numeric GitHub ID in the dashboard or API requests. Initial ingestion rebuilds that repository's vector snapshot; churn records are UPSERTed using `(repo_id, commit_sha, filename)` to avoid duplicates.

## GitHub push sync

Configure a repository webhook:

1. Payload URL: `https://personal-github-agent-api.onrender.com/webhooks/github` (or your local HTTPS tunnel URL).
2. Content type: `application/json`.
3. Secret: the same value as `WEBHOOK_SECRET`.
4. Subscribe to push events.

The API verifies the HMAC signature and records deliveries in `public.webhook_events`. Push processing compares the `before` and `after` commits, updates changed Java paths, and removes vectors for deleted or renamed-away paths.

## API routes

| Method | Route | Description |
| --- | --- | --- |
| `GET` | `/` | Health response |
| `GET` | `/docs` | Interactive API documentation |
| `POST` | `/api/repos/ingest` | Queue initial repository ingestion |
| `GET` | `/api/repos/{repo_id}/churn?days=30` | Daily commit churn |
| `GET` | `/api/repos/{repo_id}/hotspots?days=90&limit=12` | File rankings and co-change pairs |
| `POST` | `/api/repos/search` | Retrieve matching indexed code chunks |
| `POST` | `/api/repos/ask` | Plan, retrieve, critique, and answer a code question |
| `GET` | `/api/repos/threads/{thread_id}` | Read chat history |
| `POST` | `/webhooks/github` | Receive GitHub webhook events |

Example search/ask payload:

```json
{
  "repo_id": 123456789,
  "query": "Which method finds the available parking spots?",
  "top_k": 5
}
```

## Tests and CI/CD

GitHub Actions runs backend syntax, Ruff, mypy, and regression checks; frontend unit tests, production build, and Playwright tests; and builds the backend container. On pushes to the default branch, it publishes the image to GHCR and triggers Render deployment when the `RENDER_WEB_DEPLOY_HOOK` repository secret is configured.

Run backend checks from the repository root:

```sh
pip install -r requirements-dev.txt
ruff check app tests
ruff format --check app tests
mypy app tests
python -m compileall -q app tests
python -m unittest discover -s tests -v
```

Run frontend checks:

```sh
cd frontend
npm ci
npm run test
npm run build
npx playwright install chromium
npm run test:e2e
```

Automated tests use mocks for external services; they do not perform live Neon writes or real GitHub webhook deliveries. See [TESTING.md](TESTING.md) and [DEPLOYMENT.md](DEPLOYMENT.md) for additional details.

## Deployment configuration

- **Vercel:** deploy the `frontend` directory; set `NEXT_PUBLIC_API_URL` to `https://personal-github-agent-api.onrender.com`.
- **Render:** API service uses the root `render.yaml`; configure database, Redis, GitHub, Gemini, webhook secret, and frontend origin environment variables.
- **GitHub Actions:** add the Render deploy hook as repository secret `RENDER_WEB_DEPLOY_HOOK` to enable automated Render deploys after successful checks and image publication.
- **Worker:** run `venv/bin/arq app.workers.queue.WorkerSettings` on a machine that remains awake while jobs are being processed.
