"""Reject skipped and expected-failure results independently of pytest output."""


class IncompleteTests:
    def __init__(self):
        self.skipped = set()

    def pytest_collectreport(self, report):
        if report.skipped:
            self.skipped.add(report.nodeid)

    def pytest_runtest_logreport(self, report):
        if report.skipped or hasattr(report, "wasxfail"):
            self.skipped.add(report.nodeid)

    def pytest_sessionfinish(self, session, exitstatus):
        if self.skipped:
            print(f"Coverage incomplete: {len(self.skipped)} skipped or expected-failure results.")
            if not exitstatus:
                session.exitstatus = 1


def pytest_configure(config):
    config.pluginmanager.register(IncompleteTests())
