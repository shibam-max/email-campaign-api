from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from app.db import SessionLocal, create_tables
from app.errors import AppError
from app.sender import ConsoleEmailSender, EmailSender
from app.worker import CampaignWorker


def create_app(
    sender: EmailSender | None = None,
    session_factory: sessionmaker[Session] = SessionLocal,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        bind = session_factory.kw.get("bind")
        if bind is None:
            create_tables()
        else:
            create_tables(bind)
        worker = CampaignWorker(
            session_factory=session_factory,
            sender=sender if sender is not None else ConsoleEmailSender(),
        )
        application.state.campaign_worker = worker
        worker.start()
        try:
            yield
        finally:
            worker.stop()

    application = FastAPI(
        title="Email Campaign API",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": jsonable_encoder(exc.details),
                }
            },
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        issues = [
            {
                "location": error["loc"],
                "message": error["msg"],
                "type": error["type"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "details": {"issues": jsonable_encoder(issues)},
                }
            },
        )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    from app.api.routes import router

    application.include_router(router)
    return application


app = create_app()
