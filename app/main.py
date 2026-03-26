"""Application entry point for Nifty gamma/scalping alert runner."""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime

from app.config import load_config
from app.logger import setup_logging
from app.services.signal_service import SignalService, is_market_open

logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Nifty options alert system")
    parser.add_argument(
        "--mode",
        choices=["gamma", "scalp", "both"],
        default=None,
        help="Override RUN_MODE from environment",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single cycle and exit",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config()

    setup_logging(config.runtime)
    logger.info("Starting Nifty Pulse AI alert system")

    mode = args.mode or config.runtime.mode
    service = SignalService.from_config(config)

    while True:
        try:
            now = datetime.now()
            if not is_market_open(now, config.runtime.market_open_time, config.runtime.market_close_time):
                logger.info("Market closed (%s). Waiting...", now.strftime("%Y-%m-%d %H:%M:%S"))
                if args.once:
                    return
                time.sleep(config.runtime.poll_seconds)
                continue

            signals = service.run_cycle(mode)
            logger.info("Cycle complete with %d signal(s)", len(signals))

            if args.once:
                return

            time.sleep(config.runtime.poll_seconds)

        except KeyboardInterrupt:
            logger.info("Stopped by user")
            return
        except Exception as exc:
            logger.exception("Unhandled runtime error: %s", exc)
            if args.once:
                raise
            time.sleep(config.runtime.poll_seconds)


if __name__ == "__main__":
    main()
