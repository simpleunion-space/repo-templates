import logging
import signal
import time
{{PYTHON_LIBRARY_IMPORT}}
logger = logging.getLogger(__name__)


def main() -> None:
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logger.info("Worker started for %s", {{PYTHON_PROJECT_NAME_EXPRESSION}})
    while not stopping:
        time.sleep(0.1)
    logger.info("Worker stopped for %s", {{PYTHON_PROJECT_NAME_EXPRESSION}})


if __name__ == "__main__":
    main()
