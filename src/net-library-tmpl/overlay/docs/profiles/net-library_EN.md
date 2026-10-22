# .NET Library Profile

Adds the `src/{{PRJ_NAME}}.Core` library and its paired xUnit project under `tests/`. Both projects are automatically added to the root solution. When generated with application profiles, those applications receive a project reference to the library.

Use it by itself (`--profile net-library`) or add it to API/Web/Worker profiles with the repeatable `--with-profile net-library` option. `build` compiles the library into `builds/{{PRJ_NAME}}.Core/<config>`; `tests` runs format validation and xUnit.
