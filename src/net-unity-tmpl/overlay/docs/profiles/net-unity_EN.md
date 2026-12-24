# `net-unity` profile

The profile adds a C# Unity project under `src/{{PRJ_NAME}}` with a bootstrap scene, runtime code, and an EditMode test. `ProjectSettings/ProjectVersion.txt` sets the Editor version. `tests/{{PRJ_NAME}}/unity-runner.json` sets the test mode and the build scene path under `Assets/`. This profile can be combined with other .NET components. Add an explicit reference when Unity needs a `net-library` component.

## Setup

1. Install Unity CLI version `1.0.1` or later and the Editor version declared by the project. Use `unity self-update --target 1.0.1` to select a version through the CLI updater. If a package manager installed the CLI, select the version there. Install the build support module for the intended platform. [Install a Unity CLI version](https://docs.unity.com/en-us/unity-cli/use-unity-cli#install-a-specific-unity-cli-version)
2. Activate Unity Personal on the host through Unity Hub. The service account authenticates the CLI with Unity Cloud. The local license allows the Editor to run. [Unity CLI accounts and licenses](https://docs.unity.com/en-us/unity-cli/reference/accounts-licenses-cloud-commands)
3. Set the [Unity service-account](https://docs.unity.com/en-us/unity-cli/use-unity-cli#sign-in-as-a-service-account) keys in the process environment or the local Git-ignored `.env`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=key_id
UNITY_SERVICE_ACCOUNT_SECRET=key_secret
```

The process environment takes precedence over `.env`. Values can be unquoted, single-quoted, or double-quoted. Set container check variables separately in the process environment.

To share one file across projects, run `make -f make/Makefile tests UNITY_ENV_FILE="path to .env"`. Use an absolute path or a path relative to the project root. Unity builds use the same setting.

## Commands

```text
make -f make/Makefile verify
make -f make/Makefile build CONFIG=Debug
make -f make/Makefile tests
```

`verify` checks the layout, package manifest, Editor version, and selected build scene with Compose. Make checks the CLI version and runs `unity build` or `unity test` against a temporary project copy on the host. The copy excludes root-level Unity caches and local credentials according to the shared template policy, keeps normal nested Assets and `.env.example`, and rejects symbolic links and junctions. Player paths are checked for local files before publishing the build. Resolve `file:` paths relative to `Packages/` and keep their files or directories inside the copy. Compose runs tasks for ordinary .NET projects in the solution. Make records a shared Markdown report.

The default build target is `linux64` (`StandaloneLinux64`). Supported targets also include `StandaloneWindows`, `StandaloneWindows64`, `StandaloneOSX`, `Android` (APK), `WebGL`, and `iOS`. Select a target with `UNITY_BUILD_TARGET`. Windows requires the executable and data directory, macOS requires `.app` with `Contents/Info.plist` and `Contents/MacOS`, Android requires an APK containing the manifest, WebGL requires `index.html` and the `Build` directory, and iOS requires the Xcode project and `Data` directory. Use `UNITY_CLI` or `UNITY_EDITOR_PATH` to override the path to the CLI or Editor. Use `UNITY_TASK_TIMEOUT` in seconds to override the general task timeout. `CONFIG=Debug` enables Development Build.

The Linux Player artifacts go to `builds/{{PRJ_NAME}}/debug/linux64/`. Publishing the build requires a nonempty `.x86_64` executable and the `{{PRJ_NAME}}_Data/` directory. Sanitized build logs go to `.tmp/unity-build/<run-id>/{{PRJ_NAME}}/`. The test log and NUnit XML go to `.tmp/unity/<run-id>/{{PRJ_NAME}}/`. Validation requires a nonempty report from the current invocation with every test passing. Use a separate Unity Code Coverage configuration for Unity coverage.

In `Packages/manifest.json`, specify a SemVer package version or a relative `file:` path inside the project. `verify` rejects `latest` and branch references.
