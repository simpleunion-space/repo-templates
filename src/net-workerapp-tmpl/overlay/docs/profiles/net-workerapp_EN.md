# .NET Worker App Profile

Adds a long-running Worker Service without an HTTP API or UI, with a test for shutdown through `CancellationToken`. In Compose the service has no ports or bind mount; its healthcheck verifies that PID 1 is alive. When combined with other profiles, it joins the shared local stand.

The profile works without `net-library`; when that library is selected, the Worker receives a reference to `*.Core`. Run the stand with `make -f make/Makefile up` and stop it with `make -f make/Makefile down`.


The default project name is `<repository-name>.WorkerApp`. To override it during repository creation, pass `WORKERAPP_NAME=<name>` to the catalog's `generate` target.
