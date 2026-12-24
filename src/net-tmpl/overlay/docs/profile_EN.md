# .NET Foundation Profile

The `net` profile provides the shared .NET 10 foundation: solution, SDK, centrally managed test packages, and common build properties. It does not add a project or include `*.Core` by itself.

Add one or more compatible application profiles (`net-apiapp`, `net-webapp`, `net-workerapp`) and optionally `net-library`. The generator's `WITH_PROFILES` option combines components into one solution and local Compose stand. `net-library` adds `src/{{PRJ_NAME}}.Core` with its paired xUnit project and connects the library to selected applications.

The .NET branch uses `NAME`, `APIAPP_NAME`, and `WORKERAPP_NAME` in C# namespaces. Names start with an ASCII letter. Segments after a dot may start with a letter or `_`. The rest of each segment can contain ASCII letters, digits, and `_`. Segments must avoid reserved C# keywords.

The build and coverage targets use the selected MSBuild configuration from `.slnx`. The default is `Debug`. Set `CONFIG=Release` for `Release`. The runner supports C# test projects under `tests/` with the effective MSBuild property `IsTestProject=true` or an active `Microsoft.NET.Test.Sdk` reference when the property is unset. Evaluation includes imported and conditional properties and reports test projects absent from the solution before building. It runs only the test projects enabled in the selected configuration. Each test report must show at least one passing test, and coverage still applies to the configured source inventory. The shared CLI smoke test checks that `cli_smoke` entries in `tools/coverage/policy.json` match the selected `net-cliapp` components in `templates.json`. Each entry specifies a project path and expected output. Separate Coverlet evidence feeds the overall coverage gate. See [coverage.md](coverage.md).

`verify` compares the SDK version in `global.json` and the default Target Framework in `Directory.Build.props` with the generation parameters in `templates.json`. Update the corresponding receipt values if changing the repository defaults. Individual projects may override their properties.

`verify` validates component names and paths in `templates.json`, NuGet versions in projects and `Directory.Packages.props`, and the SDK tag in Dockerfiles. The SDK selected by `dotnet --version` must satisfy `rollForward` in `global.json`. The default `latestFeature` accepts a newer SDK within the same major.minor series.
