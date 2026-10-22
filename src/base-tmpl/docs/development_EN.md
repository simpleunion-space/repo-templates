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
Profile checks follow. The generated project and a verification image supply
everything needed. Cache the image before running without network access.

Extend the profile's `tools/scripts/verify.py` after the base check, or use
`VERIFY_EXTRA_COMPOSE_FILE` for additional verification services.
`BUILD_COMPOSE_FILE` and `TESTS_COMPOSE_FILE` select the build and test
configurations. To add a build, create `tools/docker/build.yaml` or set
`BUILD_COMPOSE_FILE` to another existing Compose file.
Make uses the host's Python interpreter, which can be selected with `PYTHON`.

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
