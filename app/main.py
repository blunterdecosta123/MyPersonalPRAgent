# app/main.py
import asyncio
import hashlib
import hmac
import json

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.repos import router as repos_router
from app.core.config import settings
from app.database import Base, engine, get_db
from app.models import WebhookEvent
from app.services.github_client import GitHubClient
from app.services.semantic_processor import clear_file_vectors, extract_java_chunks, index_chunks

app = FastAPI(title="Webhook Receiver")
frontend_origins = [
    origin.strip() for origin in settings.FRONTEND_ORIGINS.split(",") if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(repos_router)


# Create database tables if they don't exist
@app.on_event("startup")
async def startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/")
async def root():
    return {"message": "Webhook Receiver is running"}


@app.get("/webhooks/events")
async def view_webhook_events(limit: int = 10, db: AsyncSession = Depends(get_db)):
    """View recent webhook events - useful for debugging."""
    result = await db.execute(
        select(WebhookEvent).order_by(WebhookEvent.created_at.desc()).limit(limit)
    )
    events = result.scalars().all()
    return events


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(None),
    x_github_delivery: str = Header(None),
    x_hub_signature_256: str = Header(None),
    db: AsyncSession = Depends(get_db),
):
    # Read the request body
    body = await request.body()

    # Verify the webhook signature (we'll implement this next)
    is_valid = verify_signature(body, x_hub_signature_256)
    if not is_valid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")

    # Parse the JSON payload
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload")

    # Store the webhook event in the database
    webhook_event = WebhookEvent(
        event_type=x_github_event,
        delivery_id=x_github_delivery,
        signature=x_hub_signature_256,
        payload=payload,
        processed=False,
    )

    db.add(webhook_event)
    await db.commit()
    await db.refresh(webhook_event)

    # Process the webhook event (we'll implement this later)
    await process_webhook_event(webhook_event.id, db)

    return {"status": "success", "event_id": webhook_event.id}


def verify_signature(body, signature):
    if not signature:
        return False

    # The signature from GitHub starts with 'sha256='
    if not signature.startswith("sha256="):
        return False

    # Remove the 'sha256=' prefix
    signature = signature[7:]

    # Calculate the HMAC SHA256 signature using our webhook secret
    secret = settings.WEBHOOK_SECRET.encode()
    expected_signature = hmac.new(secret, body, hashlib.sha256).hexdigest()

    # Compare the calculated signature with the one from GitHub
    return hmac.compare_digest(expected_signature, signature)


async def process_webhook_event(event_id, db):
    # Fetch the webhook event from the database
    result = await db.execute(select(WebhookEvent).where(WebhookEvent.id == event_id))
    event = result.scalars().first()

    if not event:
        return

    try:
        # Process different event types
        if event.event_type == "push":
            await process_push_event(event)
        elif event.event_type == "pull_request":
            await process_pull_request_event(event)
        elif event.event_type == "issues":
            await process_issue_event(event)
        # Add more event types as needed

        # Mark the event as processed
        event.processed = True
        await db.commit()

    except Exception as e:
        print(f"Error processing webhook event {event_id}: {e}")


async def process_push_event(event):
    """Process a GitHub push event."""
    payload = event.payload
    repository = payload.get("repository", {})
    repo_name = repository.get("full_name", "")
    before, after = payload.get("before"), payload.get("after")
    if not repo_name or not before or not after or set(after) == {"0"}:
        return {
            "updated_files": 0,
            "indexed_chunks": 0,
            "reason": "missing range or deleted branch",
        }

    owner, repo = repo_name.split("/", 1)
    repo_id = int(repository["id"])
    github = GitHubClient()
    changed = await github.get_changed_files_between(owner, repo, before, after)

    indexed_chunks = 0
    for path, change_status in changed.items():
        await asyncio.to_thread(clear_file_vectors, repo_id, path)
        if change_status == "removed":
            continue
        source = await github.get_file_content_at_ref(owner, repo, path, after)
        if source is None:
            continue
        chunks = extract_java_chunks(source)
        if chunks:
            await asyncio.to_thread(index_chunks, chunks, repo_id, path)
            indexed_chunks += len(chunks)
    return {"updated_files": len(changed), "indexed_chunks": indexed_chunks}


async def process_pull_request_event(event):
    """Process a GitHub pull request event."""
    payload = event.payload
    action = payload.get("action")
    pr_number = payload.get("number")
    repo_name = payload.get("repository", {}).get("full_name")

    print(f"Pull request #{pr_number} {action} in {repo_name}")
    # Handle the pull request based on the action (opened, closed, etc.)


async def process_issue_event(event):
    """Process a GitHub issue event."""
    payload = event.payload
    action = payload.get("action")
    issue_number = payload.get("issue", {}).get("number")
    repo_name = payload.get("repository", {}).get("full_name")

    print(f"Issue #{issue_number} {action} in {repo_name}")
    # Handle the issue based on the action (opened, closed, etc.)
