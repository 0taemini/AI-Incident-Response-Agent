"""Real PostgreSQL CAS competition; isolated schema, no user data cleanup."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from incident_agent.domain.models import AnalysisJob, Base
from incident_agent.services import (
    claim_analysis_job,
    complete_with_stub_result,
    create_analysis_job,
    create_incident,
)


@pytest.fixture
def pg_factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required for real PostgreSQL tests")
    schema = "test_" + uuid4().hex
    admin = create_engine(url)
    if admin.dialect.name != "postgresql":
        raise ValueError("TEST_DATABASE_URL must use PostgreSQL")
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        yield sessionmaker(engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_two_workers_compete_for_one_postgresql_claim(pg_factory):
    with pg_factory.begin() as session:
        incident = create_incident(session, title="Synthetic CAS competition")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="pg-test")
    barrier = Barrier(2, timeout=10)

    def claim():
        with pg_factory.begin() as session:
            barrier.wait()
            return claim_analysis_job(session, job.id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim), pool.submit(claim)]
        assert sorted(f.result(timeout=20) for f in futures) == [False, True]
    with pg_factory() as session:
        stored = session.get(AnalysisJob, job.id)
        assert stored.attempt_count == 1
        assert stored.state == "RUNNING"


def test_two_result_writers_cannot_create_two_terminal_results(pg_factory):
    with pg_factory.begin() as session:
        incident = create_incident(session, title="Concurrent completion")
        job, _ = create_analysis_job(session, incident_id=incident.id, correlation_id="pg-test")
        assert claim_analysis_job(session, job.id)
    barrier = Barrier(2, timeout=10)

    def complete():
        try:
            with pg_factory.begin() as session:
                barrier.wait()
                complete_with_stub_result(session, job.id)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(complete), pool.submit(complete)]
        assert sorted(f.result(timeout=20) for f in futures) == [False, True]
    with pg_factory() as session:
        stored = session.get(AnalysisJob, job.id)
        assert stored.state == "COMPLETED"
        assert stored.result is not None
