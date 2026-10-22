# .NET CLI App Profile

Adds a console application runnable with `dotnet run` and its xUnit tests. The projects are automatically included in the root solution. The application works without `net-library`; when generated with that library, it receives a reference to `*.Core`.

This profile does not create a Compose runtime. Its smoke test also runs the CLI and checks the project name printed to standard output.
