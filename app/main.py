"""Application entry point for Nifty gamma/scalping alert runner."""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime

from app.config import load_config
from app.logger import setup_logging
from app.services.live_runner import LiveStreamRunner
from app.services.replay_service import ReplayService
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
    parser.add_argument(
        "--replay-file",
        default=None,
        help="Path to replay input file (.csv or .json)",
    )
    parser.add_argument(
        "--replay-mode",
        choices=["gamma", "scalp", "both"],
        default=None,
        help="Replay mode strategy selection (defaults to --mode/RUN_MODE)",
    )
    parser.add_argument(
        "--live-source",
        choices=["poll", "stream"],
        default=None,
        help="Override live ingestion mode",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config()

    setup_logging(config.runtime)
    logger.info("Starting Nifty Pulse AI alert system")

    mode = args.mode or config.runtime.mode
    service = SignalService.from_config(config)

    if args.replay_file:
        replay_mode = args.replay_mode or mode
        replay = ReplayService(service)
        replay.run(args.replay_file, replay_mode)
        logger.info("Replay completed for file=%s mode=%s", args.replay_file, replay_mode)
        return

    live_source = args.live_source or ("stream" if config.stream.enabled else "poll")
    if live_source == "stream":
        service.send_startup_alerts(mode)
        runner = LiveStreamRunner(config=config, signal_service=service, market_data=service.market_data)
        runner.run(mode)
        return

    service.send_startup_alerts(mode)

    while True:
        try:
            now = datetime.now()
            market_open = is_market_open(now, config.runtime.market_open_time, config.runtime.market_close_time)

            signals = service.run_cycle(mode, market_open=market_open)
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
