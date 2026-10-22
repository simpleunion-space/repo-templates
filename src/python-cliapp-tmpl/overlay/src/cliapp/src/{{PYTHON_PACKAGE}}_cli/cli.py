import typer
{{PYTHON_LIBRARY_IMPORT}}
app = typer.Typer(invoke_without_command=True)


@app.callback()
def main() -> None:
    typer.echo({{PYTHON_PROJECT_NAME_EXPRESSION}})
