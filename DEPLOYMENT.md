# Deployment

The FastAPI API is configured as a Render Free web service. The ARQ worker is
not deployed to Render; run it on your Mac while it is awake. The API and
worker must point to the same Neon database and Upstash Redis instance.

## Deploy the API to Render

1. Create a Blueprint in Render using this repository's `render.yaml`. It
   defines only the API web service on the Free plan.
2. Use the public GHCR image without a registry credential. If the package
   becomes private, configure a valid pull credential before redeploying.
3. Set `DATABASE_URL`, `WEBHOOK_SECRET`, `UPSTASH_REDIS_URL`, `GITHUB_TOKEN`,
   `FRONTEND_ORIGINS`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`,
   `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` in Render. The Blueprint
   selects Cloudflare Workers AI. Set `GEMINI_API_KEY` separately if switching
   back to Gemini.
4. Add the Render API deploy hook as the GitHub Actions repository secret
   `RENDER_WEB_DEPLOY_HOOK` if you want pushes to the default branch to trigger
   API redeploys.

Render Free web services can sleep after inactivity, so the first request
after an idle period may take about a minute. The Free API and local worker
setup is suitable for development and hobby use.

## Run the ARQ worker on your Mac

1. Ensure your local `.env` has the same `DATABASE_URL` and
   `UPSTASH_REDIS_URL` configured on the Render API. It also needs
   `WEBHOOK_SECRET` and a `GITHUB_TOKEN` that can read the repository.
2. From the project root, start the worker:

   ```bash
   venv/bin/arq app.workers.queue.WorkerSettings
   ```

3. Leave that terminal and your Mac running while jobs need to be processed.
   The worker consumes initial-ingestion jobs from Upstash Redis. If the Mac
   sleeps or the worker exits, queued jobs wait until it starts again.
4. To update the local worker after pulling code changes, install the current
   dependencies and restart it:

   ```bash
   venv/bin/pip install -r requirements.txt
   venv/bin/arq app.workers.queue.WorkerSettings
   ```

If the API is running locally instead of on Render, GitHub needs a reachable
HTTPS webhook URL (for example, a development tunnel) to deliver push events.

## Connect the frontend and GitHub webhook

1. In Vercel, set `NEXT_PUBLIC_API_URL` to the Render API URL and redeploy the
   frontend.
2. Set `FRONTEND_ORIGINS` on the API to the Vercel site's origin.
3. Set the GitHub webhook URL to the Render API's `/webhooks/github` endpoint
   and retain the same webhook secret configured as `WEBHOOK_SECRET`.

The CI workflow tests the backend and frontend and publishes the backend image
to GHCR. It does not deploy or start the local ARQ worker.
