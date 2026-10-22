"""Make a skipped test an explicit incomplete-coverage failure."""


def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = reporter.stats.get("skipped", []) if reporter else []
    if skipped:
        print(f"Coverage incomplete: {len(skipped)} tests were skipped.")
        session.exitstatus = 1
