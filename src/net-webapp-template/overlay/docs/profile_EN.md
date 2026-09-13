# .NET Web App Profile

This profile inherits `src/{{PROJECT_NAME}}.Core` from `net` and adds the runnable `src/{{PROJECT_NAME}}.WebApp` Razor Pages application with a `/health` endpoint. The application has matching tests and build directories.

The shared root `{{PROJECT_NAME}}.slnx` solution includes Core, WebApp, and their test projects; the workspace inherits the `ms-dotnettools.csdevkit` recommendation.

`build` compiles the library and web application into `build`; `tests` performs format validation and runs xUnit, including an HTTP check for `/health`. `make up` builds and starts the runtime image on `${SERVER_PORT:-8080}` (default `8080`), while `make down` stops the stack. The Compose healthcheck waits for a successful `/health` response.
