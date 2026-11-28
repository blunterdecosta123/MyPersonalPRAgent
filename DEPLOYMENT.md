# Deployment

The FastAPI API runs as a Render web service. The ARQ worker runs continuously
on an Oracle Cloud VM so the deployment does not require Render's paid worker
service. GitHub Actions builds one multi-architecture image, publishes it to
GHCR, triggers the Render web deploy hook, and updates the Oracle worker when
the Oracle SSH secrets are configured.

## 1. Create the Oracle Cloud VM

Create an Ubuntu VM using an Always Free eligible Ampere A1 shape in your OCI
home region. Assign a public IP, allow inbound SSH (port 22) from your trusted
IP, and use an SSH key pair. The GitHub Actions build publishes both AMD64 and
ARM64 images; the Oracle ARM VM pulls the ARM64 variant automatically.

Install Docker Engine on the VM using Docker's official Ubuntu instructions.
Add the SSH login user to the `docker` group, then reconnect so the group takes
effect. The deploy workflow expects that user to run Docker commands without
`sudo`.

Create `/etc/personal-github-agent/worker.env` on the VM and restrict it to the
VM user (`chmod 600`). Put these settings in it:

```dotenv
DATABASE_URL=<Neon connection string>
WEBHOOK_SECRET=<same secret configured in GitHub webhook settings>
UPSTASH_REDIS_URL=<Upstash Redis connection string>
GITHUB_TOKEN=<GitHub token with access to the repositories to ingest>
FRONTEND_ORIGINS=https://<your-vercel-site>
LLM_PROVIDER=gemini
GEMINI_API_KEY=<Gemini API key>
GEMINI_MODEL=gemini-3.1-flash-lite
EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
```

The same Redis instance must be configured on the API and worker. The API
enqueues ingestion jobs there; this VM's ARQ process consumes them.

## 2. Configure GitHub Actions for Oracle deployment

In the GitHub repository, open **Settings → Secrets and variables → Actions**
and add these repository secrets:

- `OCI_HOST`: the VM's public IPv4 address or DNS name.
- `OCI_USERNAME`: the Ubuntu VM's SSH login user.
- `OCI_SSH_PRIVATE_KEY`: the private key matching the public key installed on
  the VM. Do not commit this key.
- `OCI_KNOWN_HOSTS`: the VM host key line(s) to pin for SSH verification.

You can obtain the host key line from a trusted network with
`ssh-keyscan -H <VM-host>` and verify its fingerprint against the VM before
saving it. The workflow uses the built-in `GITHUB_TOKEN` only for the duration
of the deployment to pull the GHCR image; it deletes the temporary Docker
credentials when the pull finishes.

The first successful push to the default branch after adding these secrets
will deploy the worker. Later pushes will replace the container with the
commit-specific image. If the Oracle secrets are absent, CI passes but skips
the worker deploy step.

## 3. Create the Render API service

Create a Render Blueprint from `render.yaml`. It defines only the FastAPI web
service on Render's Free plan; the ARQ worker is hosted on Oracle. The free web
service can sleep when idle and may take about a minute to wake on the next
request. Do not add a Render background worker unless you intend to use a paid
plan.

If the GHCR package is private, configure Render's container registry
credential named `github-container-registry` so it can pull
`ghcr.io/blunterdecosta123/mypersonalpragent`. Alternatively, make the package
public in GitHub Packages.

Set the web service values for `DATABASE_URL`, `WEBHOOK_SECRET`,
`UPSTASH_REDIS_URL`, `GITHUB_TOKEN`, `FRONTEND_ORIGINS`, and `GEMINI_API_KEY`.
The Blueprint sets Gemini and the embedding model defaults. Add the Render web
service deploy hook as the GitHub Actions repository secret
`RENDER_WEB_DEPLOY_HOOK` to enable API redeploys after pushes.

## 4. Connect the Vercel frontend and GitHub webhook

In Vercel, set `NEXT_PUBLIC_API_URL` to the Render web service URL, then
redeploy the frontend. Set `FRONTEND_ORIGINS` on both the Render API and Oracle
worker to the Vercel site's origin. Update the GitHub repository webhook URL
to the deployed Render API's GitHub webhook endpoint, preserving the existing
webhook secret.

## Operational notes

- Oracle's Always Free capacity and reclamation rules can change; review the
  current OCI limits and set billing alerts/quotas before creating resources.
- The worker VM needs outbound HTTPS access to Neon, Upstash, GitHub, Gemini,
  and GHCR during deployment.
- Local development continues to use `.env` and the local Redis/API origins.
