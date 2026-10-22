# `net-unity` Profile

`net-unity` adds a C# Unity client with Runtime and EditMode assembly definitions under `src/{{PRJ_NAME}}`. It inherits the `net` foundation and can be combined with any .NET component. `net-library` is not automatically referenced by Unity. `tests/{{PRJ_NAME}}` contains test-runner settings in `unity-runner.json`; `builds/{{PRJ_NAME}}/<config>` is created when build artifacts are produced.

There are two execution paths.

- **Container.** For Unity `6000.3.28f1`, Compose defaults to `unityci/editor:ubuntu-6000.3.28f1-linux-il2cpp-3` and the `linux64` target. Set `UNITY_EDITOR_IMAGE` for a different Unity version or a different compatible image. Set `UNITY_BUILD_TARGET` to select another target. Run `make -f make/Makefile build CONFIG=Debug` and `make -f make/Makefile tests` from the repository root.
- **Native:** open `src/{{PRJ_NAME}}` in an installed Unity Editor or use its batch mode for tests and builds on platforms whose modules are installed. iOS requires macOS, Xcode, and iOS Build Support. Android and other platforms also require their Unity modules and SDKs.

[Unity Personal activation in GameCI](https://game.ci/docs/github/activation/)

Activate Unity Personal in Unity Hub. Set `UNITY_EMAIL` and `UNITY_PASSWORD` in the local session before running Make. On Windows, enter the credentials with `Get-Credential` and set the environment variables. Clear them when the run ends.

```powershell
$unityCredential = Get-Credential -Message 'Unity ID'
$env:UNITY_EMAIL = $unityCredential.UserName
$env:UNITY_PASSWORD = $unityCredential.GetNetworkCredential().Password
```

Make finds the ULF on the host in this order.

1. `UNITY_LICENSE_FILE` is an absolute path or a path relative to the repository root. For example, use `$env:UNITY_LICENSE_FILE = 'C:\Licenses\Unity_lic.ulf'` in PowerShell. A read error for this file stops the command.
2. `UNITY_LICENSE` supplies the ULF contents through the environment.
3. Unity's standard file location for the current OS.

| OS | Unity Personal ULF |
| --- | --- |
| Windows | `%PROGRAMDATA%\Unity\Unity_lic.ulf`, `%LOCALAPPDATA%\VirtualStore\ProgramData\Unity\Unity_lic.ulf` |
| Linux | `~/.local/share/unity3d/Unity/Unity_lic.ulf` |
| macOS | `/Library/Application Support/Unity/Unity_lic.ulf` |

Builds and tests run against temporary copies of the Unity project. The Linux Player under `builds/{{PRJ_NAME}}/debug/linux64/` has the `.x86_64` extension. The runner activates and returns the license inside a container with `python3` and `unity-editor`. Sanitized logs and fresh XML persist in `.tmp/unity-build/{{PRJ_NAME}}/` and `.tmp/unity/{{PRJ_NAME}}/`. The XML must include at least one test, and every test must pass.

The editor version is pinned in `src/{{PRJ_NAME}}/ProjectSettings/ProjectVersion.txt`.

The workspace recommends `ms-dotnettools.csdevkit` and `Unity.unity-debug`; it does not provide a Unity license or start the editor automatically.
