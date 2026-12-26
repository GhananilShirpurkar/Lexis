from app.core import network  # noqa: F401

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.auth.middleware import JWTMiddleware
from app.routers.auth import router as auth_router
from app.routers.documents import router as documents_router
from app.routers.chats import router as chats_router
from app.routers.projects import router as projects_router
from app.routers.notifications import router as notifications_router
from app.routers.users import router as users_router
from app.routers.public import router as public_router
from app.routers.workspaces import router as workspaces_router
from app.routers.retrieval import router as retrieval_router
from app.core.caching import cached_endpoint, health_cache
from app.db import base  # Register all models in SQLAlchemy registry

# Initialize FastAPI application instance
app = FastAPI(
    title="Lexis API",
    description="Backend API for Lexis SaaS RAG Application",
    version="1.0.0"
)

# Register routers
app.include_router(auth_router)
app.include_router(documents_router)
app.include_router(chats_router)
app.include_router(projects_router)
app.include_router(notifications_router)
app.include_router(users_router)
app.include_router(public_router)
app.include_router(workspaces_router)
app.include_router(retrieval_router)


from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.expiry.service import run_expiry_scan

scheduler = AsyncIOScheduler()

@app.on_event("startup")
async def start_scheduler():
    import sys
    from app.config import settings
    if "pytest" in sys.modules:
        return
    tavily_loaded = bool(settings.TAVILY_API_KEY)
    masked_key = (settings.TAVILY_API_KEY[:4] + "..." + settings.TAVILY_API_KEY[-4:]) if tavily_loaded and len(settings.TAVILY_API_KEY) > 8 else ("Set" if tavily_loaded else "Not Set")
    print(f"[STARTUP] TAVILY_API_KEY loaded: {tavily_loaded} ({masked_key})")
    scheduler.add_job(run_expiry_scan, "interval", hours=12)
    scheduler.start()
    print("Background scheduler started: run_expiry_scan registered at 12-hour intervals.")

@app.on_event("shutdown")
async def shutdown_scheduler():
    import sys
    if "pytest" in sys.modules:
        return
    scheduler.shutdown()
    print("Background scheduler shut down.")

import os
from fastapi.staticfiles import StaticFiles

# Mount static directory for avatar uploads and public media assets
static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
os.makedirs(os.path.join(static_dir, "avatars"), exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.on_event("startup")
async def init_db():
    import sys
    if "pytest" in sys.modules:
        return

    from sqlalchemy import text
    from app.config import settings
    from app.db.base_class import Base
    from app.db.session import engine, AsyncSessionLocal
    from app.db.migrate_onboarding import run_onboarding_migration

    if settings.JWT_SECRET == "development_secret_key_to_be_replaced_in_production_environments":
        print("[SECURITY WARNING] Default development JWT_SECRET is active. Set a strong JWT_SECRET in production.")

    # 1. Safe, non-destructive table creation and additive schema alignment (never drop_all!)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all, checkfirst=True)
            await conn.execute(text("ALTER TABLE citations ALTER COLUMN excerpt TYPE TEXT"))
            await conn.execute(text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS web_sources JSONB"))
            await conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS indexing_status VARCHAR(50) DEFAULT 'indexed'"))
            await conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS chunk_config JSON"))
            await conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS embedding_model_version VARCHAR(100)"))
    except Exception as schema_err:
        print(f"[STARTUP ERROR] Non-destructive schema alignment failed (run 'alembic upgrade head'): {schema_err}")

    # 3. Run onboarding migration for existing users
    try:
        async with AsyncSessionLocal() as session:
            await run_onboarding_migration(session)
    except Exception as e:
        print(f"Error running onboarding migration: {e}")

    # 4. Apply database performance indexes
    from app.db.create_indexes import apply_indexes
    try:
        await apply_indexes()
    except Exception as idx_err:
        print(f"Error applying database indexes: {idx_err}")

    # 4. Start Neon Compute keep-alive task to prevent cold starts
    import asyncio
    async def neon_keep_alive():
        while True:
            try:
                async with AsyncSessionLocal() as session:
                    await session.execute(text("SELECT 1"))
            except Exception:
                pass
            await asyncio.sleep(60)

    asyncio.create_task(neon_keep_alive())
    print("Neon DB keep-alive background task initiated (60s interval).")



# Configure CORS origins
# React + Vite development server usually runs on http://localhost:5173
from app.config import settings
import re

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
if settings.CORS_ORIGINS:
    for o in settings.CORS_ORIGINS.split(","):
        o = o.strip()
        if not o:
            continue
        # Reject wildcard origin when credentials are enabled (security risk)
        if o == "*":
            print("[SECURITY WARNING] CORS_ORIGINS contains '*' but allow_credentials=True. "
                  "Wildcard origin ignored to prevent cross-origin credential leakage.")
            continue
        # Validate origin format (scheme://host[:port])
        if not re.match(r"^https?://[^\s/]+", o):
            print(f"[SECURITY WARNING] CORS_ORIGINS entry '{o}' is not a valid origin. Skipping.")
            continue
        origins.append(o)

from app.middleware.compression import SelectiveGZipMiddleware

# Add Auth, GZip, and CORS Middleware
app.add_middleware(JWTMiddleware)
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


from fastapi import Request

@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.get("/health", tags=["Health Check"])
@cached_endpoint(health_cache, "health")
async def health_check(request: Request):
    """
    Health check endpoint returning system status and circuit breaker states (cached for 10s).
    """
    from app.core.circuit_breaker import tavily_breaker, llm_breaker, storage_breaker
    from app.cache import cache
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import text

    breakers = [tavily_breaker, llm_breaker, storage_breaker]
    all_open = all(b.state == "OPEN" for b in breakers)
    redis_connected = await cache.ping()

    db_connected = False
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
            db_connected = True
    except Exception:
        pass
    
    status_str = "healthy"
    if all_open or not redis_connected or not db_connected:
        status_str = "degraded"
    
    return {
        "status": status_str,
        "app": "Lexis RAG API",
        "version": "1.0.0",
        "database": {
            "connected": db_connected
        },
        "cache": {
            "redis_connected": redis_connected
        },
        "circuit_breakers": {
            b.name: b.get_status() for b in breakers
        }
    }

@app.get("/", tags=["Root"])
async def root():
    """
    Root route welcoming users.
    """
    return {
        "message": "Welcome to Lexis RAG API. Please visit /docs for API documentation."
    }
