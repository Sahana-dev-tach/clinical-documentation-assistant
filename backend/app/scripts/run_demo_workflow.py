"""Run the LangGraph note workflow for the seeded fictional patient over HTTP.

Usage (backend and MCP server must be running, development identity enabled, and
OPENAI_API_KEY / OPENAI_MODEL set in backend/.env; synthetic data only):

    uv run python -m app.scripts.run_demo_workflow             # start; stops at doctor review
    uv run python -m app.scripts.run_demo_workflow --approve   # start, then approve and save
    uv run python -m app.scripts.run_demo_workflow --reject    # start, then reject

Uses only the fictional SYNTHETIC-DEMO-001 records created by seed_database.
"""

import argparse
import sys

from app.scripts.send_demo_note import PATIENT_REFERENCE, _post, _seeded_ids, _show_report

SOURCE_SEGMENTS = [
    {"id": "s1", "text": "Patient reports a dry cough for three days. No fever."},
    {"id": "s2", "text": "Plan to review in 2 weeks if the cough persists."},
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--approve", action="store_true")
    choice.add_argument("--reject", action="store_true")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    patient_id, consultation_id, _ = _seeded_ids()
    print(f"Starting note workflow for fictional patient {PATIENT_REFERENCE} ...")
    status, view = _post(
        f"{args.api_url}/api/consultations/{consultation_id}/workflows/note",
        {"patient_id": patient_id, "source_segments": SOURCE_SEGMENTS},
    )
    if status != 200:
        sys.exit(f"Start failed ({status}): {view.get('detail')}")
    print(f"thread_id: {view['thread_id']}")
    print(f"status:    {view['status']}")
    if "report" in view:
        _show_report(view["report"])
    for section, text in (view.get("content") or {}).items():
        print(f"  {section}: {text}")
    if view["status"] != "awaiting_review":
        return
    if not (args.approve or args.reject):
        print("\nPaused for doctor review. Nothing saved. Re-run with --approve or --reject.")
        return

    decision = {"action": "reject"}
    if args.approve:
        decision = {
            "action": "approve",
            "review_confirmed": True,
            "acknowledged_finding_ids": [
                f["id"] for f in view["report"]["findings"] if f["severity"] == "needs_review"
            ],
        }
    print(f"\nDoctor decision: {decision['action']} ...")
    status, done = _post(f"{args.api_url}/api/workflows/{view['thread_id']}/resume", decision)
    if status != 200:
        sys.exit(f"Resume failed ({status}): {done.get('detail')}")
    print(f"status: {done['status']}" + (f"  refusal: {done['refusal_code']}" if done.get("refusal_code") else ""))
    if done.get("note_id"):
        print(f"Saved: note_id={done['note_id']} version={done['version']}")


if __name__ == "__main__":
    main()
