"""Step 5: deterministic evidence matching helpers."""

from app.guardrails import evidence as ev


def test_phrase_matching_normalises_case_spacing_units_and_punctuation() -> None:
    source = "Started Amoxicillin 500mg   oral, three times daily."

    assert ev.contains_phrase("amoxicillin 500 mg oral", source)
    assert ev.contains_phrase("three times daily", source)
    assert not ev.contains_phrase("50 mg", source)
    assert not ev.contains_phrase("amoxicillin 250 mg", source)


def test_numbers_include_number_words_and_decimals() -> None:
    assert ev.numbers("three days, 2.50 mg") == {"3", "2.5"}


def test_term_support_counts_content_terms() -> None:
    assert ev.term_support("Left basal pneumonia", "pneumonia at the left base") == (2, 3)
    assert ev.term_support("dry cough", "a dry cough") == (2, 2)


def test_negation_is_detected_near_the_term_only() -> None:
    assert ev.negates_terms("fever", "No fever.")
    assert ev.negates_terms("chest pain", "denies chest pain")
    assert not ev.negates_terms("cough", "Dry cough for three days. No fever.")


def test_hedges_and_laterality() -> None:
    assert ev.has_hedge("Possible pneumonia")
    assert ev.has_hedge("pneumonia?")
    assert not ev.has_hedge("Pneumonia confirmed on imaging")
    assert ev.laterality("crackles at the left base, both ankles") == {"left", "bilateral"}


def test_absence_detection_by_category() -> None:
    assert ev.states_absence("allergies", "Patient denies any allergies.")
    assert ev.states_absence("allergies", "NKDA")
    assert ev.states_absence("medications", "Not taking any regular medications.")
    assert not ev.states_absence("allergies", "Allergic to a synthetic substance.")
    assert not ev.states_absence("medications", "Takes medications daily.")


def test_contractions_count_as_negation() -> None:
    assert ev.has_negation("the pain doesn't travel down my leg")
    assert ev.has_negation("I haven’t had any injury")  # curly apostrophe
    assert ev.negates_terms("injury", "I haven't had any injury")
    assert ev.contains_phrase("doesn't travel", "The pain doesn't travel down my leg.")
