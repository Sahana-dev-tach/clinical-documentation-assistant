# Development and Clinical Safety Instructions

## Development

- Keep frontend, backend, database, and MCP server responsibilities separated.
- Follow the existing project structure and add only what the current milestone requires.
- Keep secrets and credentials out of source control. Load future runtime configuration
  from environment variables or an approved secret manager.
- Add focused tests for new behavior and document meaningful architectural changes.
- Do not connect to external services or databases without explicit configuration.

## Clinical safety

- Treat generated content as documentation assistance, not diagnosis, triage, or treatment
  advice. A qualified clinician remains responsible for review and sign-off.
- Preserve the source information faithfully. Never invent symptoms, findings, history,
  medications, diagnoses, or plans to fill gaps.
- Clearly retain uncertainty and missing information for clinician review; do not silently
  infer or convert uncertain statements into facts.
- Keep generated notes and follow-up content grounded in the encounter information and
  applicable clinician instructions.
- Protect patient information. Do not place real patient data in examples, tests, logs,
  prompts committed to source control, or external services unless explicitly authorized.
- Apply appropriate access controls, data minimization, and auditability when those
  capabilities are implemented.
- Escalate ambiguous or potentially unsafe content for human review rather than making
  autonomous clinical decisions.
