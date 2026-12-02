# AI Incident Response Agent

로그, 코드, 운영 문서와 외부 증거를 조사해 장애 원인 후보와 대응 방법을 제시하는 **read-only AI 분석 시스템**입니다.

이 프로젝트의 목표는 단순한 기능 구현이 아닙니다. Backend Engineering과 AI Application Engineering의 설계, 실패 처리, 검증 과정을 ADR·Contract·Test·Experiment와 재현 가능한 증거로 연결하는 것을 목표로 합니다.

## Current Status

| Item | Status |
| --- | --- |
| Phase | First Local Vertical Slice implemented |
| Contract | Accepted |
| Product Code | Local API, Outbox Relay, TaskIQ Stub Worker, SSE and versioned Result |
| Automated Test | PostgreSQL integration, real Redis/TaskIQ adapter, live HTTP SSE and failure injection |
| Benchmark / AI Evaluation | To be measured |
| Production Topology | Deferred |

첫 local vertical slice의 구현과 자동 검증이 포함돼 있습니다. 실제 AI 분석과 production 배포는 후속 범위입니다.

## What This Project Solves

장애 분석에는 서로 다른 출처의 정보가 필요합니다.

- Incident 설명과 운영 로그
- Runbook과 내부 문서
- GitHub code, commit과 pull request
- 과거 장애 및 metric
- AI가 생성한 분석과 추천 조치

이 시스템은 위   정보를 근거 단위로 구분하고, LLM 출력을 사실로 간주하지 않으며, 근거가 연결된 구조화된 결과를 만드는 방향으로 설계합니다.

MVP Agent는 분석과 제안만 수행합니다. Rollback, deployment, merge, infrastructure 변경과 같은 자율 복구 작업은 수행하지 않습니다.

## First Vertical Slice

첫 구현 범위는 AI 기능보다 비동기 처리의 정확성과 API Contract를 먼저 검증합니다.

```text
Incident 생성
  -> AnalysisJob + OutboxEvent 동일 PostgreSQL transaction
  -> Outbox Relay가 TaskIQ broker로 identifier-only message publish
  -> Stub Worker가 PostgreSQL conditional atomic claim
  -> Job state와 stage 저장
  -> Fixed Structured Result 저장
  -> Current Job API / Ephemeral SSE / Result API
```

첫 slice에서는 실제 AI 대신 `STUB`으로 표시된 고정 fixture 결과를 사용합니다.

### Included

- Incident 생성
- Transactional Outbox
- At-least-once delivery와 idempotent processing
- Worker atomic claim 경쟁 처리
- Persistent Job state와 stage-based progress
- Current Job REST API
- Ephemeral SSE progress
- Versioned Structured Result 저장과 조회
- Duplicate delivery 및 publication ordering race 검증

### Not Included Yet

- 실제 OpenAI API 호출
- LangGraph execution
- Qdrant, RAG와 GitHub API
- Document pipeline
- S3 / MinIO
- Cache
- 실제 AI evaluation와 performance benchmark
- Worker crash lease recovery
- Durable SSE event log와 cursor replay
- Production deployment topology

## Architecture

```text
Client
  | REST / SSE
  v
FastAPI ------------------------------> PostgreSQL
  |                                      ^   |
  | creates AnalysisJob + Outbox intent  |   | unpublished event
  |                                      |   v
  |                                  Outbox Relay
  |                                      |
  |                                      | identifier-only publish
  |                                      v
  |                                Redis / TaskIQ
  |                                      |
  |                                      v
  +------ current state / SSE         Worker
                                         |
                                         +---- progress / result / failure
```

후속 AI slice에서는 Worker 뒤에 Document Pipeline, Qdrant, LangGraph, RAG, GitHub와 OpenAI adapter가 연결됩니다.

### Runtime Responsibilities

| Component | Responsibility |
| --- | --- |
| FastAPI | REST API, request validation, domain transaction, Job/Outbox intent 생성, current state와 SSE |
| Outbox Relay | Unpublished outbox 조회, TaskIQ publish, publication 결과 기록 |
| Worker | Atomic execution claim, progress/result/failure 저장, 장시간 분석 workflow |
| PostgreSQL | Domain state, Job state, metadata와 Outbox의 source of truth |
| Redis / TaskIQ | At-least-once task delivery |
| Object Storage | 원본 문서와 artifact의 source of truth |
| Qdrant | 재구축 가능한 Knowledge Generation별 파생 검색 index |

FastAPI는 broker에 직접 publish하지 않으며, Queue에는 큰 payload 대신 identifier만 전달합니다.

## Job and Publication Contract

AnalysisJob lifecycle과 broker publication lifecycle을 분리합니다.

```text
Job state:  QUEUED -> RUNNING -> COMPLETED
                          +---> FAILED

Queued stage:
  WAITING_FOR_PUBLISH -> WAITING_FOR_WORKER
```

- AnalysisJob은 처음부터 `QUEUED + WAITING_FOR_PUBLISH`로 생성합니다.
- Publication 여부는 Job state가 아니라 `OutboxEvent.published_at`이 소유합니다.
- Worker는 broker message 수신만으로 실행 권한을 얻지 않습니다.
- `state = QUEUED` 조건의 PostgreSQL compare-and-set에 성공한 Worker만 실행합니다.
- Consumer가 Relay의 publication DB 기록보다 먼저 실행돼도 Job을 claim할 수 있습니다.
- 늦게 완료된 Relay transaction은 이미 `RUNNING`인 Job의 state와 stage를 되돌리지 않습니다.

첫 slice에서는 lease, heartbeat와 crash recovery를 구현하지 않습니다. 반쪽짜리 recovery mechanism 대신, 해당 요구가 구체화될 때 별도 contract로 설계합니다.

## Structured Result

Result는 향후 AI 출력을 수용할 수 있도록 versioned contract로 저장합니다.

```json
{
  "schema_version": "1.0",
  "summary": "...",
  "root_cause_candidates": [],
  "recommended_actions": [],
  "limitations": [],
  "evidence_registry": []
}
```

핵심 invariant:

- Envelope와 Payload의 `schema_version`은 같아야 합니다.
- 첫 slice의 `generator_type`은 `STUB`입니다.
- Evidence Strength는 `UNKNOWN | LOW | MEDIUM | HIGH`를 사용합니다.
- Evidence Strength는 probability 또는 calibrated confidence가 아닙니다.
- Evidence가 없는 STUB 결과는 `UNKNOWN`을 사용합니다.
- Invalid Result는 저장하지 않으며 Job을 `COMPLETED`로 전이하지 않습니다.

## Test Strategy

구현은 다음 순서를 따릅니다.

```text
Requirement -> Contract -> Test -> Implementation
```

첫 slice의 required scenario:

- Happy Path
- Duplicate Broker Delivery
- Worker Atomic Claim Competition
- Worker Failure
- Outbox Duplicate Publication
- Publication / Consumer Ordering Race
- SSE Disconnect / Reconnect
- Invalid State Transition
- Structured Result Schema 및 cross-field validation

특히 publication ordering test는 consumer가 Relay의 DB 기록보다 먼저 실행되는 상황을 재현하고, Job이 고립되지 않는지 검증합니다.

자동 검증은 Job/Outbox 및 Result/Completion transaction, PostgreSQL 동시 claim/Result 저장,
Redis/TaskIQ 중복 전달과 publication 순서 경쟁, API 계약과 실제 HTTP SSE 재연결을 포함합니다.

| Requirement | Primary executable evidence |
| --- | --- |
| MVP-R01 Incident 생성 | `tests/integration/test_api.py` |
| MVP-R02 Job/Outbox 원자성 | `test_job_lifecycle.py`, `test_atomic_failures.py` |
| MVP-R03 API broker 분리 | `tests/unit/test_runtime_boundaries.py` |
| MVP-R04 identifier-only / duplicate publication | `test_delivery.py`, `test_redis_e2e.py`, `messages.py` |
| MVP-R05 Worker atomic claim | `tests/postgres/test_concurrency.py` |
| MVP-R06 state/stage / terminal transition | `test_constraints.py`, `test_atomic_failures.py` |
| MVP-R07 attempt metadata / failure | `test_delivery.py`, `test_constraints.py` |
| MVP-R08 Result/Completion 원자성 | `test_atomic_failures.py`, `test_concurrency.py` |
| MVP-R09 current state / ephemeral SSE | `test_live_sse.py`, `test_api.py` |
| MVP-R10 versioned STUB result | `tests/unit/test_result_contract.py`, `test_atomic_failures.py` |

이 표의 경로가 짧은 테스트 파일은 `tests/integration/`에 있습니다. `test_concurrency.py`는
`tests/postgres/`에 있으며 `messages.py`는 `src/incident_agent/`의 strict message contract입니다.

## Local Development

Python 3.12 이상이 필요합니다.

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
```

로컬 API 실행 (PowerShell):

```powershell
docker compose up -d --wait
$env:DATABASE_URL = 'postgresql+psycopg://incident:local-development-only@127.0.0.1:55432/incident'
$env:APP_PROFILE = 'local'
python -m alembic upgrade head
python -m uvicorn incident_agent.api:local_app --factory --host 127.0.0.1 --port 8000
```

`/docs`에서 Incident 생성, Job 생성, 현재 상태, Result 및 SSE endpoint를 확인할 수 있습니다.
인증 우회는 명시적인 `local` profile에서만 허용됩니다.

별도 터미널에서 동일한 `DATABASE_URL`과 다음 `REDIS_URL`을 설정하고 Worker와 Relay를 각각 실행합니다.
Redis Streams의 consumer group은 기존 미처리 메시지를 읽도록 시작 위치를 `0`으로 설정합니다.

```powershell
$env:REDIS_URL = 'redis://127.0.0.1:56379/0'
python -m taskiq worker incident_agent.tasks:broker --workers 1
```

```powershell
python -m incident_agent.run_relay
```

Relay polling 기본값은 1초이며 `RELAY_POLL_SECONDS`로 변경할 수 있습니다.
발행 시도 횟수·정제된 오류·다음 발행 시각을 Outbox에 기록합니다. 연결/timeout 실패는
기본 5초 대기 후 다음 polling에서 다시 발행하며 Job lifecycle을 변경하지 않습니다.
DB publication 기록 실패 후 동일 Outbox event 재발행이 가능하며 Worker CAS로 중복 실행을 차단합니다.
PostgreSQL 동시 claim과 실제 Redis Streams/TaskIQ receiver를 통한 API→Relay→Worker→Result
경로를 검증합니다. Redis E2E는 publication DB 기록보다 consumer가 먼저 완료되는 순서와
동일 이벤트의 중복 전달도 확인합니다.
DB는 state/stage 조합을 check constraint로 검증합니다. 마이그레이션 테스트는 PostgreSQL의
격리된 schema에서 upgrade→downgrade→upgrade와 ORM metadata 정합성을 확인합니다.

PostgreSQL로 전체 테스트 실행 (각 테스트는 임시 schema를 생성하고 해당 schema만 정리합니다):

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://incident:local-development-only@127.0.0.1:55432/incident'
$env:TEST_REDIS_URL = 'redis://127.0.0.1:56379/0'
python -m pytest -q
```

## Development Workflow

자동 개발은 최신 `develop`에서 작업 브랜치를 만들어 진행합니다. 작업 단위의 테스트와
Ruff 검사를 통과한 변경을 커밋·푸시한 뒤 `develop`에 머지하고 푸시합니다.
충돌, 검증 실패 또는 branch protection이 발생하면 머지를 강행하지 않고 원인을 보고합니다.
첫 수직 슬라이스 전체의 완료 여부는 각 작업 단위 머지와 별도로 계약의 완료 조건에 따라 판단합니다.

환경변수가 없으면 빠른 검증을 위해 SQLite in-memory database를 사용하고 실환경 전용 테스트는
skip합니다. 위 두 환경변수를 설정하면 PostgreSQL transaction·동시성, Redis/TaskIQ 전달,
실제 HTTP SSE와 migration roundtrip까지 검증합니다.

원시 출력과 환경 패키지 목록을 로컬 `artifacts/verification`에 보존하려면 다음을 실행합니다.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify.ps1
```

이 명령의 실행 정책은 해당 프로세스에만 적용됩니다. 검증에는 synthetic fixture만 사용하며
latency/throughput, AI quality 또는 비용 개선 수치를 측정하지 않습니다.

알려진 범위: Worker claim 이후 process crash 자동 복구와 lease, durable SSE replay, production 인증과
DB role별 권한 구성은 제공하지 않습니다. Worker 책임 경계는 현재 코드 및 architecture test로
검증합니다. Upstream Starlette의 httpx deprecation warning이 남아 있으며 테스트 실패는 아닙니다.

## Technology Direction

아래는 전체 Accepted architecture 방향입니다. 현재 slice에는 FastAPI, PostgreSQL, Redis/TaskIQ만
연결돼 있으며 AI·Object Storage·observability stack은 후속 범위입니다.

| Area | Technology |
| --- | --- |
| API / Backend | Python, FastAPI |
| Domain State | PostgreSQL |
| Async Job | Redis, TaskIQ |
| Workflow | LangGraph |
| Vector Search | Qdrant |
| Model API | OpenAI API |
| Object Storage | MinIO for local, AWS S3 for production |
| Observability | OpenTelemetry, Prometheus, Grafana, Langfuse |

OpenAI baseline identifier는 2026-08-28 공식 문서 확인 기준 `gpt-5.6-terra`입니다. Model availability와 account access는 실제 구현 및 운영 시점에 다시 검증합니다.

## Engineering Records

로컬 개발 환경의 `docs/`에는 다음 engineering record가 있습니다. 이 디렉터리는 프로젝트 소유자의 의도에 따라 Git에서 제외되어 있습니다.

```text
docs/
├─ PROJECT_CONTEXT.md
├─ PORTFOLIO_REQUIREMENTS.md
├─ adr/
├─ architecture/
├─ contracts/
├─ experiments/
├─ troubleshooting/
├─ portfolio/
└─ handoff/CURRENT_STATUS.md
```

- ADR: 결정의 Context, Alternatives, Trade-off와 reversal condition
- Contract: User Journey, Domain, API/SSE, Test와 Structured Result schema
- Experiment: 실행 전 계획과 실행 후 재현 가능한 raw evidence
- Troubleshooting: 실제 또는 의도적으로 재현한 failure만 기록
- Evidence Log: 구현·테스트·측정 결과와 portfolio claim 연결


실행과 검증 명령은 위 Local Development 절을 참고합니다.
