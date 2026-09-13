# .NET Desktop App Profile

This profile inherits `src/{{PROJECT_NAME}}.Core` from `net` and adds the cross-platform Avalonia application `src/{{PROJECT_NAME}}.DesktopApp`. The Avalonia version is pinned in `Directory.Packages.props`.

The shared root `{{PROJECT_NAME}}.slnx` solution includes Core, DesktopApp, and their test projects; the workspace inherits the `ms-dotnettools.csdevkit` recommendation.

`build` compiles the library and desktop application into `build`, while `tests` runs format validation and xUnit tests without opening a GUI. It does not create a Compose runtime; after checks, run the GUI natively on the host with `dotnet run --project src/{{PROJECT_NAME}}.DesktopApp/{{PROJECT_NAME}}.DesktopApp.csproj`.
