import ast
from pathlib import Path


def imported_modules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_api_has_no_transitive_broker_dependency():
    root = Path(__file__).resolve().parents[2] / "src"
    pending = ["incident_agent.api"]
    seen = set()
    forbidden = {
        "taskiq",
        "taskiq_redis",
        "redis",
        "incident_agent.tasks",
        "incident_agent.relay",
        "incident_agent.publishing",
    }
    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        assert not any(module == item or module.startswith(item + ".") for item in forbidden)
        if not module.startswith("incident_agent"):
            continue
        path = root.joinpath(*module.split(".")).with_suffix(".py")
        if path.exists():
            pending.extend(imported_modules(path))


def test_worker_runtime_calls_no_general_incident_commands():
    root = Path(__file__).resolve().parents[2] / "src" / "incident_agent"
    for name in ("worker.py", "tasks.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        called = {
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert not called & {"create_incident", "create_analysis_job"}
