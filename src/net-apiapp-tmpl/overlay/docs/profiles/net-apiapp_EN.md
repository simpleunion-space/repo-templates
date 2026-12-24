# .NET API App Profile

Adds a minimal ASP.NET Core HTTP API with `/health` and an integration test. The health response contains `status`, `project` and the current API name in `component`. In local Compose the service is published at `127.0.0.1:${API_PORT:-8081}`. The container uses the ASP.NET runtime image and no bind mount.

The profile can be combined with any .NET branch profile, including `net-webapp`, `net-workerapp`, `net-desktopapp`, `net-unity`, and `net-library`. The shared .NET foundation is applied once; the API joins the root solution and runtime Compose stack.


The default project name is `<repository-name>.Api`. To override it during repository creation, pass `APIAPP_NAME=<name>` to the catalog's `generate` target.
