"""Run optional project unittest tests for the base profile."""

from run_unit_tests import NO_TESTS, run_project_tests


if __name__ == "__main__":
    if not run_project_tests():
        print("SKIP: no unittest files under tests. Add tests or configure TESTS_COMPOSE_FILE.")
        raise SystemExit(NO_TESTS)
