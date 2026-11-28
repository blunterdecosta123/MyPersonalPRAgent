# Testing

GitHub Actions runs these checks on pushes and pull requests. The GHCR publish
and optional Render deploy steps run only after the backend and frontend checks
pass.

## Backend

From the repository root, install the development tools and dependencies:

```sh
python -m pip install -r requirements-dev.txt
```

Run lint, formatting, type, and regression checks:

```sh
ruff check app tests
ruff format --check app tests
mypy app tests
python -m compileall -q app tests
python -m unittest discover -s tests -v
```

## Frontend

```sh
cd frontend
npm ci
npm run test
npm run build
npx playwright install chromium
npm run test:e2e
```

Vitest covers request payload construction and churn response normalization.
Playwright runs the built Next.js app in Chromium and checks both a successful
repository question with a citation and the visible error state. The browser
tests stub the API, so they do not call Neon, Redis, GitHub, or an LLM.
