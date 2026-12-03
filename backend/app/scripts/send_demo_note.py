"""Send a synthetic note for the seeded fictional patient through the guardrail API.

Usage (backend and MCP server must be running):

    uv run python -m app.scripts.send_demo_note            # validate only
    uv run python -m app.scripts.send_demo_note --approve  # validate, approve, save
    uv run python -m app.scripts.send_demo_note --broken   # a note the guardrails block

Uses only the fictional SYNTHETIC-DEMO-001 records created by seed_database.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

from sqlalchemy import select

from app.config.settings import Settings
from app.database.connection import get_session_factory
from app.models import Consultation, Patient
from app.schemas.clinical_note import NOTE_SECTIONS

PATIENT_REFERENCE = "SYNTHETIC-DEMO-001"
SOURCE_TEXT = "Patient reports a dry cough for three days."


def _seeded_ids() -> tuple[str, str, str]:
    with get_session_factory()() as session:
        row = session.execute(
            select(Patient.id, Consultation.id, Consultation.clinician_id)
            .join(Consultation, Consultation.patient_id == Patient.id)
            .where(Patient.reference_code == PATIENT_REFERENCE)
        ).first()
    if row is None:
        sys.exit("Seeded patient not found. Run: uv run python -m app.scripts.seed_database")
    return str(row[0]), str(row[1]), str(row[2])


def _note(patient_id: str, *, broken: bool) -> dict[str, Any]:
    quote = "productive cough with blood" if broken else "dry cough for three days"
    draft: dict[str, Any] = {name: {"status": "not_documented"} for name in NOTE_SECTIONS}
    draft["presenting_complaint"] = {
        "status": "documented",
        "statements": [{
            "kind": "text",
            "provenance": "ai_generated",
            "text": "Dry cough for three days",
            "evidence": [{"source_id": "s1", "quote": quote}],
        }],
    }
    return {
        "patient_id": patient_id,
        "source_segments": [{"id": "s1", "text": SOURCE_TEXT}],
        "draft": draft,
    }


def _post(url: str, body: dict[str, Any]) -> tuple[int, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")
    except urllib.error.URLError:
        sys.exit(f"Could not reach {url}. Is the backend running on port 8000?")


def _show_report(report: dict[str, Any]) -> None:
    print(f"\nGuardrail decision: {report['decision'].upper()}")
    for item in report["findings"]:
        print(f"  [{item['severity']}] {item['code']} at {item['field_path']}")
        print(f"      {item['message']}")
    if not report["findings"]:
        print("  No findings.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--approve", action="store_true", help="approve and save after validating")
    parser.add_argument("--broken", action="store_true", help="send a note with a fake quote")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    patient_id, consultation_id, clinician_id = _seeded_ids()
    settings = Settings()
    if not settings.dev_clinician_identity_enabled or str(settings.dev_clinician_user_id) != clinician_id:
        sys.exit(
            "Set these in backend/.env, then restart the backend:\n"
            "  DEV_CLINICIAN_IDENTITY_ENABLED=true\n"
            f"  DEV_CLINICIAN_USER_ID={clinician_id}"
        )

    base = f"{args.api_url}/api/consultations/{consultation_id}/clinical-note"
    body = _note(patient_id, broken=args.broken)
    print(f"Sending note for fictional patient {PATIENT_REFERENCE} ...")
    status, result = _post(f"{base}/validate", body)
    if status != 200:
        sys.exit(f"Validate failed ({status}): {result.get('detail')}")
    _show_report(result["report"])
    print("\nRendered note (what the doctor would approve):")
    for section, text in result["content"].items():
        print(f"  {section}: {text}")

    if not args.approve:
        print("\nNothing was saved. Re-run with --approve to approve and save.")
        return

    body["review_confirmed"] = True
    body["acknowledged_finding_ids"] = [
        item["id"] for item in result["report"]["findings"] if item["severity"] == "needs_review"
    ]
    print(f"\nApproving (acknowledging {len(body['acknowledged_finding_ids'])} warning(s)) ...")
    status, result = _post(f"{base}/approve", body)
    if status == 200:
        print(f"Saved: note_id={result['note_id']} version={result['version']}")
    else:
        detail = result.get("detail")
        print(f"Refused ({status}):")
        print(json.dumps(detail, indent=2) if isinstance(detail, dict) else f"  {detail}")


if __name__ == "__main__":
    main()
