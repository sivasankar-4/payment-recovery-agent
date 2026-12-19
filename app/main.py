import os
import time
from collections import defaultdict, deque

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.webhook_controller import router as webhook_router
from app.api.payments import router as payments_router
from app.api.audit_logs import router as audit_logs_router

from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.database import create_tables

load_dotenv()


app = FastAPI()

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(webhook_router)
app.include_router(payments_router)
app.include_router(audit_logs_router)

if (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="assets",
    )


@app.get("/")
def serve_frontend():
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return {"detail": "Frontend not built. Run `npm run build` in frontend/."}
    return FileResponse(index)

create_tables()

if os.getenv("DEMO_SEED", "").lower() == "true":
    from app.seed import seed_demo_data

    seed_demo_data()


# Basic per-IP rate limit on public data/webhook routes (in-memory;
# resets on restart, which is fine for a single-instance demo).
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def rate_limit(request, call_next):
    if request.url.path.startswith(("/api/", "/webhooks/")):
        now = time.monotonic()
        # Render sits behind Cloudflare, which sets CF-Connecting-IP itself
        # and rejects client-supplied values. X-Forwarded-For is not used:
        # its leftmost entry is client-controlled and forgeable.
        client_ip = request.headers.get("cf-connecting-ip", "").strip() or (
            request.client.host if request.client else "unknown"
        )
        bucket = _hits[client_ip]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= RATE_LIMIT_PER_MINUTE:
            from fastapi.responses import JSONResponse

            return JSONResponse(
                status_code=429, content={"detail": "Rate limit exceeded"}
            )
        bucket.append(now)
    return await call_next(request)


@app.get("/health")
def health_check():
    return {"status": "Recovery agent is running"}