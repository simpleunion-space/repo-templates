# .NET Desktop App Profile

This profile adds the cross-platform Avalonia application `src/{{PRJ_NAME}}.DesktopApp`. Avalonia versions are combined with the versions from other selected components in `Directory.Packages.props`. When `net-library` is selected during generation, the application receives a reference to `*.Core`.

The shared root `{{PRJ_NAME}}.slnx` solution includes the selected projects and their test projects; the workspace inherits the `ms-dotnettools.csdevkit` recommendation.

`build` compiles the desktop application into `builds/<component>/<configuration>/`. `tests` validates formatting and runs xUnit. The headless test loads the theme and window markup in memory. Coverlet includes `.axaml` in overall coverage. To launch the GUI on the host, run `dotnet run --project src/{{PRJ_NAME}}.DesktopApp/{{PRJ_NAME}}.DesktopApp.csproj`.
