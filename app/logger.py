"""Centralized logging setup."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import RuntimeConfig
from app.models.trap_analysis import TrapAnalysis


def setup_logging(runtime: RuntimeConfig) -> None:
    """Configure console + file logging once at startup."""
    Path(runtime.log_file).parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(runtime.log_level)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if root.handlers:
        for handler in root.handlers:
            handler.setFormatter(formatter)
        return

    console = logging.StreamHandler()
    console.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        runtime.log_file,
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    root.addHandler(console)
    root.addHandler(file_handler)


def log_trap_decision(
    strategy: str,
    action_before: str,
    trap_analysis: TrapAnalysis,
    final_action: str,
    confidence: float,
) -> None:
    logger = logging.getLogger("app.trap")
    logger.info(
        "[%s] TRAP FILTER: %s -> %s | trap_type=%s | trap_risk=%.2f | flags=%s | confidence=%.2f | reason=%s",
        strategy,
        action_before,
        final_action,
        trap_analysis.trap_type,
        trap_analysis.trap_risk_score,
        trap_analysis.trap_flags,
        confidence,
        trap_analysis.trap_reason,
    )
