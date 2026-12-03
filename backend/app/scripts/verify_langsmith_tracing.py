"""Send two synthetic traces to LangSmith and verify redaction on the stored runs.

Uses only fictional values. Requires LANGSMITH_TRACING=true and LANGSMITH_API_KEY in
the backend .env (or process environment). Run from the backend directory:

    uv run python -m app.scripts.verify_langsmith_tracing
"""

import json
import sys
import time
import warnings
from typing import Any
from uuid import UUID

from langsmith import Client

from app.config.settings import Settings
from app.core.tracing import build_langsmith_client, configure_tracing, traced_operation

SYNTHETIC_PATIENT_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
SYNTHETIC_NAME = "Testy McSynthetic"
SYNTHETIC_EMAIL = "synthetic.patient@example.invalid"
SYNTHETIC_NOTE = "SYNTHETIC-NOTE-MARKER fictional cough for three days. " * 10
SYNTHETIC_PASSWORD = "SYNTHETIC-PASSWORD-MARKER"
SENSITIVE_MARKERS = [
    SYNTHETIC_PATIENT_ID,
    SYNTHETIC_NAME,
    SYNTHETIC_EMAIL,
    "SYNTHETIC-NOTE-MARKER",
    SYNTHETIC_PASSWORD,
]


def _read_run_with_retry(client: Client, run_id: UUID, *, expect_end: bool) -> Any:
    last_error: Exception | None = None
    for _ in range(20):
        try:
            # read_run is deprecated in langsmith 0.16 (removal after 2027-01-31); its
            # replacement needs project/trace IDs. Migrate when the SDK is upgraded.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                run = client.read_run(run_id)
            if not expect_end or run.end_time is not None:
                return run
        except Exception as exc:  # noqa: BLE001 - runs are ingested asynchronously
            last_error = exc
        time.sleep(1.5)
    raise RuntimeError(f"Run {run_id} was not readable from LangSmith.") from last_error


def _serialize(run: Any) -> str:
    data = run.model_dump() if hasattr(run, "model_dump") else run.dict()
    return json.dumps(data, default=str)


def main() -> int:
    settings = Settings()
    if not settings.langsmith_tracing or settings.langsmith_api_key is None:
        print("Set LANGSMITH_TRACING=true and LANGSMITH_API_KEY to run this check.")
        return 2

    client = build_langsmith_client(settings)
    status = configure_tracing(settings, client=client)
    if not status.enabled:
        print(f"Tracing is not enabled: {status.reason}")
        return 2

    # Raw synthetic sensitive values are passed deliberately to prove the client hooks
    # redact them. Application code should send summaries rather than raw content.
    with traced_operation(
        "verification.synthetic_success",
        inputs={
            "patient_id": SYNTHETIC_PATIENT_ID,
            "transcript": SYNTHETIC_NOTE,
            "lookup": f"contact {SYNTHETIC_EMAIL}",
            "password": SYNTHETIC_PASSWORD,
            "operation": "synthetic tracing verification",
        },
        metadata={"verification": True},
    ) as success_run:
        success_run.end(outputs={"clinical_note": SYNTHETIC_NOTE, "status": "ok"})

    try:
        with traced_operation(
            "verification.synthetic_error", metadata={"verification": True}
        ) as error_run:
            raise RuntimeError(f"synthetic failure for {SYNTHETIC_NAME}")
    except RuntimeError:
        pass

    client.flush()

    failures: list[str] = []
    for run_id in (success_run.id, error_run.id):
        stored = _read_run_with_retry(client, run_id, expect_end=True)
        payload = _serialize(stored)
        leaked = [marker for marker in SENSITIVE_MARKERS if marker in payload]
        print(f"- {stored.name}: status={stored.status} error={stored.error!r}")
        print(f"  inputs={stored.inputs}")
        print(f"  outputs={stored.outputs}")
        print(f"  run_id={run_id}")
        if leaked:
            failures.append(f"{stored.name} leaked {len(leaked)} synthetic marker(s)")

    if failures:
        print("FAILED: " + "; ".join(failures))
        return 1
    print(f"OK: traces stored in project '{status.project_name}' with no synthetic "
          "sensitive markers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
