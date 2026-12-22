import logging
import signal
from typing import Any


logger = logging.getLogger(__name__)


def start_trading(args: dict[str, Any]) -> int:
    """Main entry point for trading mode"""
    # Import here to avoid loading worker module when it's not used
    from freqtrade.util.delay_sigterm import delay_sigterm
    from freqtrade.worker import Worker

    worker = None

    def term_handler(signum, frame):
        # stop_after_loop (fork): hold the stop until the running iteration has finished
        if worker is not None and worker.request_stop():
            return
        delay_sigterm.handler(signum, frame)

    # Create and run worker
    try:
        signal.signal(signal.SIGTERM, term_handler)
        worker = Worker(args)
        worker.run()
    finally:
        if worker:
            logger.info("worker found ... calling exit")
            worker.exit()
    return 0
