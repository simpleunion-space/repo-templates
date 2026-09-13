# .NET CLI App Profile

This profile inherits the `src/{{PROJECT_NAME}}.Core` library from `net` and adds the runnable `src/{{PROJECT_NAME}}.CliApp` command-line application. Both components have matching tests and build directories.

The shared root `{{PROJECT_NAME}}.slnx` solution includes Core, CliApp, and their test projects; the workspace inherits the `ms-dotnettools.csdevkit` recommendation.

`build` compiles the library and application into `build`, while `tests` runs format validation, xUnit tests, and a CLI smoke run. This CLI profile does not create a Compose runtime; run it with `dotnet run --project src/{{PROJECT_NAME}}.CliApp/{{PROJECT_NAME}}.CliApp.csproj`.
