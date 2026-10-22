import logging
import signal
from threading import Event
{{PYTHON_LIBRARY_IMPORT}}
logger = logging.getLogger(__name__)


def run(stop_event: Event) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logger.info("Worker started for %s", {{PYTHON_PROJECT_NAME_EXPRESSION}})
    stop_event.wait()
    logger.info("Worker stopped for %s", {{PYTHON_PROJECT_NAME_EXPRESSION}})


def main() -> None:
    stop_event = Event()
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop_event.set())
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
    run(stop_event)


if __name__ == "__main__":
    main()
