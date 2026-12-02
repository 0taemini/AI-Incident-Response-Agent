"""Local-only REST API. API imports no broker or worker runtime."""

import asyncio
import json
import os
from typing import Annotated
from uuid import uuid4

from fastapi import Body, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session, sessionmaker

from incident_agent.db import build_engine, build_session_factory
from incident_agent.domain.models import AnalysisJob, utc_now
from incident_agent.services import create_analysis_job, create_incident


class IncidentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=20000)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title must not be blank")
        return value.strip()


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


EMPTY_INPUT = EmptyInput()


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def snapshot(session: Session, job_id: str) -> dict:
    job = session.get(AnalysisJob, job_id)
    if job is None:
        raise ApiError(404, "ANALYSIS_JOB_NOT_FOUND", "Analysis job not found.")
    path = f"/api/v1/analysis-jobs/{job.id}"
    return {
        "analysis_job_id": job.id,
        "incident_id": job.incident_id,
        "state": job.state,
        "current_stage": job.current_stage,
        "attempt_count": job.attempt_count,
        "last_error": job.last_error,
        "next_attempt_at": job.next_attempt_at,
        "result_available": job.state == "COMPLETED" and job.result is not None,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "links": {"self": path, "events": path + "/events", "result": path + "/result"},
    }


def create_app(
    factory: sessionmaker[Session], *, profile: str, poll_seconds: float = 0.5
) -> FastAPI:
    if profile != "local":
        raise ValueError(
            "Only explicit local profile is supported until authentication is implemented"
        )
    if poll_seconds <= 0:
        raise ValueError("poll_seconds must be positive")
    app = FastAPI(title="Incident Response Agent (local)")

    def error(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "details": {},
                    "request_id": uuid4().hex,
                }
            },
        )

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, exc: ApiError):
        return error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return error(400, "VALIDATION_ERROR", "Request does not match the API contract.")

    @app.exception_handler(Exception)
    async def internal_error(_request: Request, _exc: Exception):
        return error(500, "INTERNAL_ERROR", "An internal error occurred.")

    @app.post("/api/v1/incidents", status_code=201)
    def incident_create(body: IncidentInput):
        with factory.begin() as session:
            incident = create_incident(session, title=body.title, description=body.description)
            return {
                "incident_id": incident.id,
                "title": incident.title,
                "description": incident.description,
                "created_at": incident.created_at,
                "updated_at": incident.updated_at,
                "links": {"create_analysis_job": f"/api/v1/incidents/{incident.id}/analysis-jobs"},
            }

    @app.post("/api/v1/incidents/{incident_id}/analysis-jobs", status_code=202)
    def job_create(incident_id: str, body: Annotated[EmptyInput, Body()] = EMPTY_INPUT):
        with factory.begin() as session:
            try:
                job, _ = create_analysis_job(
                    session, incident_id=incident_id, correlation_id=uuid4().hex
                )
            except LookupError:
                raise ApiError(404, "INCIDENT_NOT_FOUND", "Incident not found.") from None
            return snapshot(session, job.id)

    @app.get("/api/v1/analysis-jobs/{job_id}")
    def job_get(job_id: str):
        with factory() as session:
            return snapshot(session, job_id)

    @app.get("/api/v1/analysis-jobs/{job_id}/result")
    def result_get(job_id: str):
        with factory() as session:
            current = snapshot(session, job_id)
            if not current["result_available"]:
                raise ApiError(409, "RESULT_NOT_AVAILABLE", "Analysis result is not available.")
            result = session.get(AnalysisJob, job_id).result
            return {
                "result_id": result.id,
                "analysis_job_id": job_id,
                "schema_version": result.schema_version,
                "generator_type": result.generator_type,
                "payload": result.payload,
                "created_at": result.created_at,
            }

    @app.get("/api/v1/analysis-jobs/{job_id}/events")
    async def events(job_id: str, request: Request):
        with factory() as session:
            snapshot(session, job_id)  # Resolve 404 before starting the stream.

        async def stream():
            previous = None
            while not await request.is_disconnected():
                with factory() as session:
                    current = snapshot(session, job_id)
                terminal = current["state"] in {"COMPLETED", "FAILED"}
                signature = (current["state"], current["current_stage"], current["attempt_count"])
                if signature != previous:
                    name = (
                        "job.snapshot"
                        if previous is None
                        else ("job.terminal" if terminal else "job.progress")
                    )
                    data = {
                        "event_version": "1",
                        "analysis_job_id": job_id,
                        "state": current["state"],
                        "stage": current["current_stage"],
                        "attempt_count": current["attempt_count"],
                        "emitted_at": utc_now(),
                    }
                    if terminal:
                        data["result_available"] = current["result_available"]
                    yield f"event: {name}\ndata: {json.dumps(jsonable_encoder(data))}\n\n"
                    previous = signature
                else:
                    yield ": keepalive\n\n"
                if terminal:
                    break
                await asyncio.sleep(poll_seconds)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )

    return app


def local_app() -> FastAPI:
    engine = build_engine(os.environ["DATABASE_URL"])
    return create_app(build_session_factory(engine), profile=os.environ["APP_PROFILE"])
