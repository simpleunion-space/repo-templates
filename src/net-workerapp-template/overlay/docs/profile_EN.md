# .NET Worker App Profile

This profile inherits the `src/{{PROJECT_NAME}}.Core` library from `net` and adds a long-running `src/{{PROJECT_NAME}}.WorkerApp` service based on the .NET Generic Host. The worker contains no API, UI, HTTP ports, or external infrastructure.

The shared root `{{PROJECT_NAME}}.slnx` solution includes Core, WorkerApp, and their test projects; the workspace inherits the `ms-dotnettools.csdevkit` recommendation.

`build` compiles the library and Worker into `build`, while `tests` runs format validation and an xUnit Worker-lifecycle test. `make up` builds and starts an isolated runtime image, and `make down` stops it. The Compose healthcheck confirms that the Worker remains live as PID 1 without exposing a network endpoint.
