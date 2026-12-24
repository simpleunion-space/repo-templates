# Development

Run `make -f make/Makefile <command>` from the repository root. Commands include `help`, `verify`, `build`, `tests`, `up`, and `down`. `build` defaults to Debug. `CONFIG=Release` selects Release. Artifacts go to `builds/<component>/debug` or `builds/<component>/release`. `up/down` use `local` by default. `ENV=local_docker` selects the environment that rebuilds images. The base profile explains when a command is inapplicable. To run full Local VM tests, open the infrastructure repository and run `make -f make/Makefile tests LOCAL_VM=1`.

## Local template verification

The generator stores effective path requirements in `contract.pathRequirements`
inside `templates.json`. The `verify` container checks required files and
directories, the types of present optional paths, and unresolved template
tokens. At the root of a Git repository it checks the worktree and index
with `git diff --check` and `git diff --cached --check`. If a valid linked
worktree pointer leads to metadata the container cannot access, `verify`
reports that it skipped the Git check and continues verifying the project.
Required paths and explicitly managed paths use regular files and directories.
Token scanning excludes local secrets and temporary files. Unspaced double
braces around uppercase letters, digits, or underscores are reserved for the
generator. Use spaces in literal documentation examples, as in `{{ EXAMPLE_NAME }}`.
Profile checks follow. The generated project and a verification image supply
everything needed. Make rebuilds the verification image when the Dockerfile changes.
For offline verification, prepare the task and dependency images under their original
Compose names and run `make -f make/Makefile verify VERIFY_BUILD=0`. This mode uses
local images without pulling or building. It removes the isolated run's containers
and networks and retains the prepared images.

For the standard `verify`, `build` and `tests` tasks, Make disables automatic
loading of the root `.env` in Compose. A read-only `.dockerignore`
mount covers `/workspace/.env` when the host file exists. With no host file,
that path stays absent. The `.env.example` file remains available. When adding
a task that mounts the entire project, copy the guard from `tools/docker/verify.yaml`.
The `up` and `down` commands pass the root `.env` for runtime interpolation.

Extend the profile's `tools/scripts/verify.py` after the base check, or use
`VERIFY_EXTRA_COMPOSE_FILE` for additional verification services.
`BUILD_COMPOSE_FILE` and `TESTS_COMPOSE_FILE` select the build and test
configurations. To add a build, create `tools/docker/build.yaml` or set
`BUILD_COMPOSE_FILE` to another existing Compose file. Unity builds run through
Unity CLI on the host and can run without a build Compose file.
Make uses the host's Python interpreter, which can be selected with `PYTHON`.

In check Compose files, use the `io.repo-template.role: task` label to identify
jobs to run directly. Mark supporting services with `io.repo-template.role: helper`
and reference them through `depends_on`. Files without these labels keep the
legacy selection of services that are not dependencies. Use
`condition: service_completed_successfully` for one-shot dependencies.
Runs with dependencies use a dedicated Compose project. Make checks that
required dependencies are present and in the required state after each task,
including successful one-shot tasks and healthy services for
`condition: service_healthy`. Supporting containers are removed after the run.
`TEMPLATE_TASK_TIMEOUT` sets the timeout for one command in seconds (3600 by default).

The base `tests` target discovers Python unittest modules under `tests/`,
including nested directories. An empty suite with no test files produces a
`SKIP` report with a reason. Test files with no collected cases or only skipped
cases fail the check. The base test container can read source files and write
to `.tmp/`. Set `TESTS_COMPOSE_FILE` to use another test tool.
Exit code 77 from a Compose task indicates a skip. All `verify` tasks must pass.
A full, justified skip is allowed for `build` and `tests`. Mixing passed and
skipped tasks is an incomplete result.

## Environments

Set `LOCAL_COMPOSE_FILE` or `LOCAL_DOCKER_COMPOSE_FILE` before including
`make/common.mk` to choose the Compose file for a mode.
`LOCAL_COMPOSE_SERVICES` and `LOCAL_DOCKER_COMPOSE_SERVICES` accept service names
separated by spaces. Both modes default to all services in
`tools/docker/compose.yaml`. `local` runs `up -d`, while `local_docker` runs
`up --build -d`. The default stop command is `stop`. A profile may set
`LOCAL_DOCKER_DOWN=down`.

Make calls Docker Compose directly. If the selected mode has no Compose file,
the target reports that the environment is inapplicable.

The base profile discovers `tests/**/test_*.py` even in nested directories without `__init__.py`. It ignores local `.venv`, `.tmp` and cache directories. Each discovered module must run at least one passing test.
