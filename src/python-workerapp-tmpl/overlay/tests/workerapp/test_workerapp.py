from threading import Event, Thread

from {{PYTHON_PACKAGE}}_worker.__main__ import run


def test_worker_stops_when_cancelled() -> None:
    stop_event = Event()
    thread = Thread(target=run, args=(stop_event,))
    thread.start()
    stop_event.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
