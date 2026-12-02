# .NET Library Profile

Adds the `src/{{PRJ_NAME}}.Core` library and its paired xUnit project under `tests/`. Both projects are automatically added to the root solution. When generated with application profiles, those applications receive a project reference to the library.

When creating a repository, set `PROFILE=net-library` or include `net-library` in the `WITH_PROFILES` list for the catalog's `generate` target. `build` compiles the library into `builds/{{PRJ_NAME}}.Core/<config>`. `tests` checks formatting and runs xUnit.
