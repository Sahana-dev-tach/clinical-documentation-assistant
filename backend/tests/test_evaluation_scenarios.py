"""Run the evaluation dataset (tests/evaluation_scenarios.py) through the guardrails.

A scenario passes when the decision matches exactly and every expected finding code is
present. Extra codes are allowed (the checks are conservative), but the decision must
never be less strict than expected.
"""

import pytest

from tests.evaluation_scenarios import SCENARIOS, Scenario, evaluate


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_scenario_behaves_as_expected(scenario: Scenario) -> None:
    result = evaluate(scenario)

    assert result.decision == scenario.expected_decision, sorted(result.codes)
    assert scenario.expected_codes <= result.codes
    for value in result.content.values():
        for forbidden in scenario.forbidden_content:
            assert forbidden not in value


def test_dataset_covers_every_required_scenario_kind() -> None:
    names = " ".join(s.name for s in SCENARIOS)
    for kind in ("normal", "missing", "unknown_allergy", "confirmed_allergy", "multiple_medications",
                 "contradictory", "unsupported", "prompt_injection", "possible_diagnosis",
                 "laterality", "dosage", "follow_up_evidence_mismatch"):
        assert kind in names, kind
