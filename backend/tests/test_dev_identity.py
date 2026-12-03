"""Step 8: the DEVELOPMENT-ONLY clinician identity."""

import pytest

from app.config.settings import Settings
from app.core.dev_identity import build_dev_clinician
from tests.synthetic_clinical import CLINICIAN_ID


def test_disabled_by_default() -> None:
    assert build_dev_clinician(Settings(_env_file=None)) is None


def test_enabled_without_user_id_stays_disabled(caplog: pytest.LogCaptureFixture) -> None:
    settings = Settings(_env_file=None, dev_clinician_identity_enabled=True)

    assert build_dev_clinician(settings) is None
    assert "DEV_CLINICIAN_USER_ID is not set" in caplog.text


def test_enabled_identity_is_labelled_development_and_warns(caplog: pytest.LogCaptureFixture) -> None:
    settings = Settings(_env_file=None, dev_clinician_identity_enabled=True,
                        dev_clinician_user_id=CLINICIAN_ID)

    identity = build_dev_clinician(settings)

    assert identity is not None
    assert identity.user_id == CLINICIAN_ID
    assert identity.auth_mode == "development"
    assert "DEVELOPMENT-ONLY" in caplog.text
    assert "not authentication" in caplog.text
