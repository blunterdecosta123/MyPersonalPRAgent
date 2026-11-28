# Deployment

The backend and ARQ worker use the same GHCR image. GitHub Actions runs the
existing checks, builds the image, and publishes commit tagged and `latest`
tags. On the repository's default branch, it triggers the Render web and worker
deploy hooks when the corresponding GitHub Actions secrets are present.

## One-time setup

1. Push this project to its GitHub repository and enable Actions with package
   write access. The workflow publishes `ghcr.io/<owner>/<repository>`.
2. Make the GHCR package public, or add a Render container-registry credential
   named `github-container-registry` that can pull the package.
3. The image URLs in `render.yaml` are set to
   `ghcr.io/blunterdecosta123/mypersonalpragent`, matching this repository.
   Create the Blueprint in Render from this file. It creates separate web and
   ARQ worker services; the worker is required for queued ingestion.
4. Add these values to both Render services when prompted:
   `DATABASE_URL` (Neon URL), `WEBHOOK_SECRET`, `UPSTASH_REDIS_URL`,
   `GITHUB_TOKEN`, and `FRONTEND_ORIGINS` (the deployed Vercel origin, such as
   `https://your-app.vercel.app`).
5. The Blueprint uses Gemini in production because a Render container cannot
   reach Ollama running on your laptop. Add `GEMINI_API_KEY` to both services.
   To use Ollama instead, set `LLM_PROVIDER=ollama` and set `OLLAMA_BASE_URL`
   to a separately hosted, reachable Ollama server; `localhost` will not work.
6. Copy each Render service's deploy hook into GitHub repository Actions
   secrets named `RENDER_WEB_DEPLOY_HOOK` and `RENDER_WORKER_DEPLOY_HOOK`.
7. In Vercel, set `NEXT_PUBLIC_API_URL` to the Render web service URL, then
   redeploy the frontend. Set the same Vercel origin as `FRONTEND_ORIGINS` in
   Render so browser requests pass CORS checks.

The `starter` plans in `render.yaml` require a paid Render plan for the
background worker. Confirm the current service pricing in Render before
creating the Blueprint. Local development continues to use the `.env` values
and the existing `localhost` frontend origins.
