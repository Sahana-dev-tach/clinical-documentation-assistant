"""Basic application logging configuration."""

import logging
from typing import Literal


def configure_logging(
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"],
) -> None:
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
