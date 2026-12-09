"""Logging setup for the application."""

import logging


def configure_logging() -> None:
    """Configure consistent console logging."""
    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        level=logging.INFO,
    )
