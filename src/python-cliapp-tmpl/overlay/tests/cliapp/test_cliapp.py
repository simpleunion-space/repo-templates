from typer.testing import CliRunner

from {{PYTHON_PACKAGE}}_cli.cli import app


def test_cli_prints_the_project_name() -> None:
    result = CliRunner().invoke(app, [])
    assert result.exit_code == 0
    assert "{{PRJ_NAME}}" in result.stdout
