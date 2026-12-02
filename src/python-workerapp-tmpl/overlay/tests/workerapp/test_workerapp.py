import signal
import subprocess
import sys
import time

import {{PYTHON_PACKAGE}}_worker as worker


def test_worker_stops_on_sigterm(tmp_path) -> None:
    logfile = tmp_path / "worker.log"
    with (
        logfile.open("w", encoding="utf-8") as log,
        subprocess.Popen([sys.executable, "-m", worker.__name__], stderr=log) as process,
    ):
        try:
            deadline = time.monotonic() + 10
            while "Worker started" not in logfile.read_text(encoding="utf-8"):
                assert process.poll() is None
                assert time.monotonic() < deadline, "Worker did not start in time"
                time.sleep(0.02)
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=10) == 0
            assert "Worker stopped" in logfile.read_text(encoding="utf-8")
        finally:
            if process.poll() is None:
                process.kill()
