# .NET Foundation Profile

The `net` profile provides the shared .NET 10 foundation: solution, SDK, centrally managed test packages, and common build properties. It does not add a project or include `*.Core` by itself.

Add one or more compatible application profiles (`net-apiapp`, `net-webapp`, `net-workerapp`) and optionally `net-library`. The generator's `WITH_PROFILES` option combines components into one solution and local Compose stand. `net-library` adds `src/{{PRJ_NAME}}.Core` with its paired xUnit project and connects the library to selected applications.

The .NET branch uses `NAME`, `APIAPP_NAME`, and `WORKERAPP_NAME` in C# namespaces. Names start with an ASCII letter. Segments after a dot may start with a letter or `_`. The rest of each segment can contain ASCII letters, digits, and `_`. Segments must avoid reserved C# keywords.

The shared CLI smoke test checks that `cli_smoke` entries in `tools/coverage/policy.json` match the selected `net-cliapp` components in `templates.json`. Each entry specifies a project path and expected output. Separate Coverlet evidence feeds the overall coverage gate. See [coverage.md](coverage.md).
