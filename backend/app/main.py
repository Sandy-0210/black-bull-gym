import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .config import get_settings
from .routers import assistant, auth, members, memberships, operations, platform, reports, training, whatsapp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("api")


def create_app() -> FastAPI:
    settings = get_settings()
    settings.check_production()
    app = FastAPI(title="BLACK BULL Gym API", version="0.1.0",
                  docs_url=None if settings.app_env == "production" else "/docs")
    app.add_middleware(
        CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST", "PUT"], allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(IntegrityError)
    async def conflict(_: Request, exc: IntegrityError):
        log.warning("Integrity error: %s", type(exc.orig).__name__)
        return JSONResponse({"detail": "That conflicts with an existing record"}, status_code=409)

    for module in (auth, members, memberships, whatsapp, operations, training, reports, assistant, platform):
        app.include_router(module.router)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
