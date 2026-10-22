from {{PYTHON_PACKAGE}}_library import project_name


def test_project_name_is_available() -> None:
    assert project_name() == "{{PRJ_NAME}}"
