# .NET Web App Profile

Adds a Razor Pages application with `/health` and an integration test. In local Compose it is published at `127.0.0.1:${SERVER_PORT:-8080}`; runtime uses an ASP.NET image with no bind mount. When selected with API and Worker profiles, all services join one stand.

The profile works without `net-library`; when the library is selected, the application receives a reference to `*.Core`. Use `make -f make/Makefile up` and `make -f make/Makefile down` for the local stand.
