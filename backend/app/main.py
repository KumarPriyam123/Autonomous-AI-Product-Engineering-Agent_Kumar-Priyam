"""FastAPI entry point. In production it also serves the built React app."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import auth, cases, demo, insights, ownership, product, system
from .api import evals as evals_api
from .config import get_settings
from .core import events
from .db import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    events.bind_loop(asyncio.get_running_loop())
    init_db()
    if get_settings().seed_on_startup:
        from .seed import seed_if_empty

        seed_if_empty()
    _prepare_evals()
    task = asyncio.create_task(_followup_scheduler()) if get_settings().followup_scheduler else None
    yield
    if task:
        task.cancel()


def _prepare_evals() -> None:
    """Close runs a previous process left open; show the committed results on a fresh install."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        evals_api.mark_interrupted(db)
        from evals.store import import_baseline_if_empty

        import_baseline_if_empty(db)
    except Exception:  # evals are optional: never block startup
        logging.getLogger("credresolve.evals").exception("could not prepare eval results")
        db.rollback()
    finally:
        db.close()


async def _followup_scheduler() -> None:
    """Ownership loop: works off due follow-ups in a worker thread every ``followups.tick_seconds``."""
    from .agent import followups
    from .agent.policy import get_policy

    log = logging.getLogger("credresolve.scheduler")
    while True:
        tick = float((get_policy().data.get("followups") or {}).get("tick_seconds", 30))
        await asyncio.sleep(max(5.0, tick))
        try:
            stats = await asyncio.to_thread(followups.tick)
            if stats.get("acted") or stats.get("lapsed") or stats.get("errors"):
                log.info("follow-ups: %s", stats)
        except Exception:  # keep the loop alive whatever happens
            log.exception("follow-up tick failed")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="CredResolve API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=True,
        allow_methods=["*"], allow_headers=["*"],
    )
    app.include_router(auth.router)
    app.include_router(cases.router)
    app.include_router(product.router)
    app.include_router(system.router)
    app.include_router(ownership.router)
    app.include_router(insights.router)
    app.include_router(demo.router)
    app.include_router(evals_api.router)

    dist = s.frontend_dist
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                from fastapi import HTTPException

                raise HTTPException(404, "Not found")
            target = dist / full_path
            if full_path and target.is_file():
                return FileResponse(target)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
