"""Exercise isolation and editor invocation for repeated named Unity projects."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.generators import generate_repository, named
from tools.generators.manifest import DEFAULT_VERSIONS

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = [("net-unity", "Client"), ("net-apiapp", "Api"), ("net-unity", "Game")]

CLI = """\
#!/usr/bin/env python3
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
if args == ["--version"]:
    assert "UNITY_SERVICE_ACCOUNT_ID" not in os.environ
    assert "UNITY_SERVICE_ACCOUNT_SECRET" not in os.environ
    print(os.getenv("STUB_CLI_VERSION", "1.0.1"))
    sys.exit(0)
print(*args, sep="\\n")
assert "--non-interactive" in args
assert os.getenv("UNITY_SERVICE_ACCOUNT_ID") == "fixture-identity"
secret = os.environ["UNITY_SERVICE_ACCOUNT_SECRET"]
assert secret == "fixture-secret<&>"
print(secret)
project = Path(args[1])
assert not (project / "Library").exists()
assert not (project / "Builds").exists()
assert (project / "Assets/Library/fixture.txt").is_file()
assert not (project / "Assets/StreamingAssets/.env").exists()
assert not (project / "Assets/StreamingAssets/fixture.pem").exists()
assert (project / "Assets/StreamingAssets/.env.example").is_file()
(project / "editor-wrote-here").touch()
mode = os.getenv("STUB_RESULT", "pass")
if mode == "timeout":
    print(secret, flush=True)
    time.sleep(30)
if args[0] == "build":
    assert "--args=-nographics" not in args
    assert "--no-provenance" in args
    assert args[args.index("--output") + 1] == os.environ["UNITY_BUILD_OUTPUT"]
    assert (project / os.environ["UNITY_BUILD_SCENE"]).is_file()
    Path(args[args.index("--log-file") + 1]).write_text(secret, encoding="utf-8")
    output = Path(os.environ["UNITY_BUILD_OUTPUT"])
    output.write_text("" if mode == "empty-player" else mode, encoding="utf-8")
    if mode != "missing-player-data":
        data = output.with_name(f"{output.stem}_Data")
        data.mkdir()
        (data / "globalgamemanagers").write_text("fixture", encoding="utf-8")
        if mode == "local-artifact":
            (data / "leaked.pem").write_text("synthetic local secret", encoding="utf-8")
    if mode == "nonzero":
        sys.exit(7)
    sys.exit(0)
assert args[0] == "test"
assert args[args.index("--mode") + 1] == "EditMode"
assert args[args.index("--report-format") + 1] == "nunit"
if marker := os.getenv("STUB_RACE"):
    race = Path(marker)
    if mode == "missing":
        (race / "waiting").touch()
        wait_for = race / "finished"
    else:
        wait_for = race / "waiting"
    deadline = time.monotonic() + 10
    while not wait_for.is_file():
        assert time.monotonic() < deadline
        time.sleep(0.02)
if mode in {"missing", "nonzero"}:
    sys.exit(7 if mode == "nonzero" else 0)
passed_case = '<test-case result="Passed"><output>fixture-secret&lt;&amp;&gt;</output></test-case>'
failed_case = '<test-case result="Failed"/>'
skipped_case = '<test-case result="Skipped"/>'
def report(result="Passed", total=1, passed=1, failed=0, skipped=0, cases=passed_case):
    return (
        f'<test-run result="{result}" total="{total}" passed="{passed}" failed="{failed}" '
        f'skipped="{skipped}" inconclusive="0">{cases}</test-run>'
    )
outputs = {
    "pass": report(),
    "malformed": "<broken",
    "empty": report(total=0, passed=0, cases=""),
    "failed": report(result="Failed", passed=0, failed=1, cases=failed_case),
    "skipped": report(total=2, skipped=1, cases=passed_case + skipped_case),
    "casefailed": report(cases=failed_case),
    "mismatch": report(cases=""),
}
results = Path(args[args.index("--output") + 1])
results.write_text(outputs[mode], encoding="utf-8")
"""


DOCKER = """\
#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
assert os.getenv("COMPOSE_DISABLE_ENV_FILE") == "1"
assert "UNITY_SERVICE_ACCOUNT_ID" not in os.environ
assert "UNITY_SERVICE_ACCOUNT_SECRET" not in os.environ
assert "UNITY_ENV_FILE" not in os.environ
assert "MAKEFLAGS" not in os.environ
assert "MAKEOVERRIDES" not in os.environ
with Path("docker-tasks.txt").open("a", encoding="utf-8") as stream:
    stream.write(" ".join(args) + "\\n")
if "config" in args:
    service = Path(args[args.index("-f") + 1]).stem
    print(json.dumps({"services": {service: {}}}))
"""


class UnityComponentsTest(unittest.TestCase):
    def test_unity_version_defaults_in_regular_and_named_generation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            parent = Path(tmp)
            regular, components = parent / "regular", parent / "components"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", regular, DEFAULT_VERSIONS)
            named.generate("Demo", [("net-unity", "Game")], components)
            for repository, project in ((regular, "Demo"), (components, "Game")):
                version = repository / "src" / project / "ProjectSettings/ProjectVersion.txt"
                self.assertIn("m_EditorVersion: 6000.3.28f1", version.read_text(encoding="utf-8"))
                receipt = json.loads((repository / "templates.json").read_text(encoding="utf-8"))
                self.assertEqual("6000.3.28f1", receipt["generation"]["versions"]["UnityVersion"])
                self.assertTrue((repository / "tools/scripts/native_tasks.py").is_file())
            other = parent / "overridden"
            named.generate(
                "Demo",
                [("net-unity", "Game")],
                other,
                DEFAULT_VERSIONS | {"UnityVersion": "6000.3.27f1"},
            )
            version = other / "src/Game/ProjectSettings/ProjectVersion.txt"
            self.assertIn("m_EditorVersion: 6000.3.27f1", version.read_text(encoding="utf-8"))

    def test_repeated_unity_guids_services_and_local_contract(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            base = Path(tmp)
            output = base / "Проект с пробелом" / "result"
            other = base / "second"
            for destination in (output, other):
                named.generate("Demo", COMPONENTS, destination)
            sets = []
            for name in ("Client", "Game"):
                source = output / "src" / name
                for asset in (source / "Assets").rglob("*"):
                    if not asset.name.endswith(".meta"):
                        self.assertTrue(Path(str(asset) + ".meta").is_file(), str(asset))
                guids = set()
                for meta in source.rglob("*.meta"):
                    match = re.search(r"(?m)^guid: ([0-9a-f]{32})$", meta.read_text())
                    self.assertIsNotNone(match, str(meta))
                    guids.add(match.group(1))
                    self.assertEqual(
                        meta.read_bytes(), (other / meta.relative_to(output)).read_bytes()
                    )
                self.assertGreater(len(guids), 5)
                self.assertEqual(len(guids), len(list(source.rglob("*.meta"))))
                sets.append(guids)
                self.assertTrue((output / "tests" / name / "unity-runner.json").is_file())
                result = subprocess.run(
                    [sys.executable, f"tools/scripts/verify-unity-{name.lower()}.py"],
                    cwd=output,
                    check=False,
                    capture_output=True,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                compose = (output / "tools/docker/verify.yaml").read_text(encoding="utf-8")
                script = f"verify-unity-{name.lower()}"
                self.assertIn(f"  {script}:\n", compose)
                self.assertIn(f"{script}.py", compose)
            for task in ("tests", "build"):
                compose = (output / f"tools/docker/{task}.yaml").read_text(encoding="utf-8")
                self.assertNotIn(f"{task}-unity", compose)
            self.assertFalse(sets[0] & sets[1])
            old = {
                match.group(1)
                for meta in (ROOT / "src/net-unity-tmpl/overlay/src").rglob("*.meta")
                if (match := re.search(r"(?m)^guid: ([0-9a-f]{32})$", meta.read_text()))
            }
            self.assertFalse(old & (sets[0] | sets[1]))
            self.assertTrue((output / "src/Api").exists())
            self.assertFalse((output / "src/Demo").exists())
            receipt = json.loads((output / "templates.json").read_text(encoding="utf-8"))
            paths = {item["path"] for item in receipt["contract"]["pathRequirements"]}
            self.assertTrue(
                {
                    "tests/Client/unity-runner.json",
                    "tests/Game/unity-runner.json",
                    "tools/scripts/native_tasks.py",
                }
                <= paths
            )

    def test_unity_verify_checks_the_package_manifest_editor_and_configured_scene(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", output, DEFAULT_VERSIONS)
            documents = {
                "src/Demo/Packages/manifest.json": "{}",
                "src/Demo/ProjectSettings/ProjectVersion.txt": "m_EditorVersion: invalid",
                "tests/Demo/unity-runner.json": '{"platform":"EditMode","scene":"../escape.unity"}',
            }
            for name, value in documents.items():
                with self.subTest(path=name):
                    file = output / name
                    original = file.read_bytes()
                    file.write_text(value, encoding="utf-8")
                    verify = subprocess.run(
                        [sys.executable, "tools/scripts/verify-unity.py"],
                        cwd=output,
                        check=False,
                        capture_output=True,
                    )
                    self.assertNotEqual(verify.returncode, 0)
                    file.write_bytes(original)
            version = output / "src/Demo/ProjectSettings/ProjectVersion.txt"
            original = version.read_bytes()
            version.write_text("m_EditorVersion: 6000.3.1f1\n", encoding="utf-8")
            verify = subprocess.run(
                [sys.executable, "tools/scripts/verify-unity.py"],
                cwd=output,
                check=False,
                capture_output=True,
            )
            self.assertIn(b"differs from templates.json", verify.stderr)
            version.write_bytes(original)
            manifest = output / "src/Demo/Packages/manifest.json"
            original = manifest.read_bytes()
            package = output / "src/Demo/Local Package"
            package.mkdir()
            (package / "package.json").write_text(
                '{"name":"example.local","version":"1.0.0"}', encoding="utf-8"
            )
            for reference, valid in (
                ("1.2.3-preview.2", True),
                ("latest", False),
                ("main", False),
                ("https://example.invalid/repository.git#main", False),
                ("file:../Local Package", True),
                ("file:../../Local Package", False),
                ("file:C:/Local Package", False),
                ("file:/Local Package", False),
                ("file:../Missing", False),
            ):
                with self.subTest(reference=reference):
                    manifest.write_text(
                        json.dumps({"dependencies": {"example.local": reference}}),
                        encoding="utf-8",
                    )
                    verify = subprocess.run(
                        [sys.executable, "tools/scripts/verify-unity.py"],
                        cwd=output,
                        check=False,
                        capture_output=True,
                    )
                    self.assertEqual(valid, verify.returncode == 0, verify.stderr)
            manifest.write_bytes(original)
            (output / "src/Demo/Assets/Demo/Scenes/Bootstrap.unity").unlink()
            verify = subprocess.run(
                [sys.executable, "tools/scripts/verify-unity.py"],
                cwd=output,
                check=False,
                capture_output=True,
            )
            self.assertNotEqual(verify.returncode, 0)
            self.assertIn(b"Unity build scene", verify.stderr)

    @unittest.skipIf(os.name == "nt", "the executable Python CLI fixture uses a POSIX shebang")
    def test_make_runner_isolates_unity_cli_and_refuses_bad_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            base = Path(tmp)
            output = base / "Проект с пробелом" / "result"
            named.generate("Demo", COMPONENTS, output)
            unity_only = base / "unity-only"
            named.generate("Demo", [("net-unity", "Game")], unity_only)
            runner = base / "unity CLI"
            runner.write_text(CLI, encoding="utf-8")
            runner.chmod(0o755)
            docker = base / "docker"
            docker.write_text(DOCKER, encoding="utf-8")
            docker.chmod(0o755)
            env = dict(
                os.environ,
                PATH=f"{base}{os.pathsep}{os.environ['PATH']}",
                UNITY_CLI=str(runner),
                UNITY_BUILD_TARGET="linux64",
                UNITY_SERVICE_ACCOUNT_ID="fixture-identity",
            )
            env.pop("UNITY_SERVICE_ACCOUNT_SECRET", None)
            shared = base / "Общие настройки Unity" / ".env"

            def run(
                task,
                mode="pass",
                repository=output,
                *,
                race=None,
                version="1.0.1",
                target="linux64",
            ):
                settings = {**env, "STUB_RESULT": mode, "STUB_CLI_VERSION": version}
                settings["UNITY_BUILD_TARGET"] = target
                if mode == "timeout":
                    settings["UNITY_TASK_TIMEOUT"] = "1"
                if repository == output:
                    settings["UNITY_ENV_FILE"] = str(shared)
                    settings["MAKEFLAGS"] = "UNITY_ENV_FILE=fixture"
                    settings["MAKEOVERRIDES"] = "UNITY_SERVICE_ACCOUNT_SECRET=fixture-secret<&>"
                if race is not None:
                    settings["STUB_RACE"] = str(race)
                return subprocess.run(
                    [sys.executable, "tools/scripts/run_compose.py", task],
                    cwd=repository,
                    env=settings,
                    text=True,
                    capture_output=True,
                    check=False,
                )

            missing = run("tests", repository=unity_only)
            self.assertNotEqual(0, missing.returncode)
            self.assertIn("UNITY_SERVICE_ACCOUNT_SECRET", missing.stderr)
            shared.parent.mkdir()
            for file in (unity_only / ".env", shared):
                file.write_text(
                    "UNITY_SERVICE_ACCOUNT_ID=ignored\n"
                    "UNITY_SERVICE_ACCOUNT_SECRET='fixture-secret<&>'\n",
                    encoding="utf-8-sig",
                )
            duplicate = shared.read_text(encoding="utf-8-sig")
            shared.write_text(
                duplicate + "UNITY_SERVICE_ACCOUNT_SECRET=duplicate-fixture\n", encoding="utf-8"
            )
            failed = run("tests")
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("Duplicate Unity credential", failed.stderr)
            self.assertNotIn("duplicate-fixture", failed.stderr)
            shared.write_text(duplicate, encoding="utf-8-sig")
            for repository, project in ((unity_only, "Game"), (output, "Client"), (output, "Game")):
                source = repository / "src" / project
                (source / "Library").mkdir()
                (source / "Builds").mkdir()
                assets = source / "Assets/Library"
                assets.mkdir()
                (assets / "fixture.txt").touch()
                streaming = source / "Assets/StreamingAssets"
                streaming.mkdir()
                for name in (".env", "fixture.pem", ".env.example"):
                    (streaming / name).write_text("synthetic fixture", encoding="utf-8")
            for version in ("1.0.0", "1.0.1-rc.1", "unknown"):
                with self.subTest(version=version):
                    old_cli = run("tests", repository=unity_only, version=version)
                    self.assertNotEqual(0, old_cli.returncode)
                    self.assertIn("Unity CLI", old_cli.stderr)
                    self.assertFalse((unity_only / ".tmp/unity").exists())
            tested_unity_only = run("tests", repository=unity_only)
            self.assertEqual(0, tested_unity_only.returncode, tested_unity_only.stderr)
            self.assertFalse((unity_only / "docker-tasks.txt").exists())
            tested = run("tests")
            self.assertEqual(0, tested.returncode, tested.stdout + tested.stderr)
            built = run("build")
            self.assertEqual(0, built.returncode, built.stdout + built.stderr)
            calls = (output / "docker-tasks.txt").read_text(encoding="utf-8")
            self.assertRegex(calls, r"\brun --rm (?:--name \S+ )?tests\b")
            self.assertRegex(calls, r"\brun --rm (?:--name \S+ )?build\b")
            self.assertNotIn(str(shared), calls)
            self.assertFalse((output / ".env").exists())
            for name in ("Client", "Game"):
                (evidence,) = (output / ".tmp/unity").glob(f"*/{name}/results.xml")
                self.assertFalse((output / "src" / name / "editor-wrote-here").exists())
                self.assertIn("[redacted]", evidence.read_text(encoding="utf-8"))
                build_folder = output / "builds" / name / "debug/linux64"
                self.assertTrue((build_folder / f"{name}.x86_64").is_file())
                self.assertTrue((build_folder / f"{name}_Data/globalgamemanagers").is_file())
                (log,) = (output / ".tmp/unity-build").glob(f"*/{name}/cli.log")
                build_log = log.read_text(encoding="utf-8")
                self.assertIn(f"{name}.Editor.TemplateBuild.Build", build_log)
                self.assertIn("StandaloneLinux64", build_log)
                self.assertNotIn("fixture-secret", build_log)
            for mode in ("nonzero", "empty-player", "missing-player-data", "local-artifact"):
                with self.subTest(build=mode):
                    failed_build = run("build", mode)
                    self.assertNotEqual(0, failed_build.returncode)
                    self.assertEqual(
                        "pass", (output / "builds/Client/debug/linux64/Client.x86_64").read_text()
                    )

            unknown = run("build", target="unsupported-target")
            self.assertNotEqual(0, unknown.returncode)
            self.assertIn("Unsupported UNITY_BUILD_TARGET", unknown.stderr)
            prior_runs = set((output / ".tmp/unity-build").iterdir())
            timed_out = run("build", "timeout")
            self.assertNotEqual(0, timed_out.returncode)
            self.assertIn("exceeded 1 seconds", timed_out.stderr)
            (run_dir,) = set((output / ".tmp/unity-build").iterdir()) - prior_runs
            log = (run_dir / "Client/cli.log").read_text(encoding="utf-8")
            self.assertNotIn("fixture-secret", log)
            self.assertEqual(
                "pass", (output / "builds/Client/debug/linux64/Client.x86_64").read_text()
            )

            for mode in (
                "missing",
                "nonzero",
                "malformed",
                "empty",
                "failed",
                "skipped",
                "casefailed",
                "mismatch",
            ):
                with self.subTest(mode=mode):
                    self.assertEqual(0, run("tests").returncode)
                    evidence_root = output / ".tmp/unity"
                    earlier_runs = set(evidence_root.iterdir())
                    result = run("tests", mode)
                    self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
                    if mode in {"missing", "nonzero"}:
                        (run_dir,) = set(evidence_root.iterdir()) - earlier_runs
                        self.assertFalse((run_dir / "Client/results.xml").exists())

            def complete_run():
                result = run("tests", repository=unity_only, race=base)
                (base / "finished").touch()
                return result

            with ThreadPoolExecutor(max_workers=2) as pool:
                without_xml = pool.submit(run, "tests", "missing", unity_only, race=base)
                self.assertEqual(pool.submit(complete_run).result().returncode, 0)
                self.assertNotEqual(without_xml.result().returncode, 0)

    def test_unity_staging_rejects_symlink_before_copying_its_target(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            root = Path(tmp)
            output = root / "project"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", output, DEFAULT_VERSIONS)
            fixture = root / "fixture.txt"
            fixture.write_text("test data", encoding="utf-8")
            try:
                (output / "src/Demo/Assets/source-link.txt").symlink_to(fixture)
            except OSError:
                self.skipTest("This filesystem cannot create a test symlink.")
            check = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "from pathlib import Path; import sys; "
                        "sys.path.insert(0, 'tools/scripts'); "
                        "from unity_project import staged_project\n"
                        "with staged_project(Path('src/Demo')):\n"
                        "    print('staging passed')"
                    ),
                ],
                cwd=output,
                check=False,
                capture_output=True,
            )
            self.assertNotEqual(0, check.returncode)
            self.assertIn(b"Link or reparse point", check.stderr)
            self.assertEqual(b"", check.stdout)

    def test_unity_staging_omits_local_inputs_and_preserves_nested_assets(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", output, DEFAULT_VERSIONS)
            source = output / "src/Demo"
            for name in ("Library", "Assets/Library", "Assets/StreamingAssets"):
                (source / name).mkdir()
            for name in (
                "Library/cache.bin",
                "Assets/Library/fixture.txt",
                "Assets/StreamingAssets/.env",
                "Assets/StreamingAssets/fixture.pem",
                "Assets/StreamingAssets/fixture.pem.meta",
                "Assets/StreamingAssets/.env.example",
            ):
                (source / name).write_text("synthetic fixture", encoding="utf-8")
            script = """
import sys
from pathlib import Path
sys.path.insert(0, 'tools/scripts')
from unity_project import staged_project
with staged_project(Path('src/Demo')) as copy:
    assert not (copy / 'Library').exists()
    assert (copy / 'Assets/Library/fixture.txt').is_file()
    assets = copy / 'Assets/StreamingAssets'
    assert (assets / '.env.example').is_file()
    assert not (assets / '.env').exists()
    assert not (assets / 'fixture.pem').exists()
    assert not (assets / 'fixture.pem.meta').exists()
"""
            result = subprocess.run(
                [sys.executable, "-B", "-c", script], cwd=output, check=False, capture_output=True
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue((source / "Assets/StreamingAssets/fixture.pem").is_file())

    def test_unity_requires_target_specific_player_artifacts(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", output, DEFAULT_VERSIONS)
            script = """
import sys
import zipfile
from pathlib import Path
sys.path.insert(0, 'tools/scripts')
from native_tasks import player_complete
scratch = Path('.tmp/player-formats')
scratch.mkdir(parents=True)
for folder, platform, player, child in (
    ('linux', 'linux64', 'Game.x86_64', 'Game_Data/globalgamemanagers'),
    ('windows', 'standalonewindows64', 'Game.exe', 'Game_Data/globalgamemanagers'),
):
    directory = scratch / folder
    directory.mkdir()
    path = directory / player
    path.write_bytes(b'player')
    assert not player_complete(path, platform)
    data = directory / child
    data.parent.mkdir()
    data.write_bytes(b'data')
    assert player_complete(path, platform)

app = scratch / 'Game.app'
(app / 'Contents/MacOS').mkdir(parents=True)
(app / 'Contents/MacOS/Game').write_bytes(b'player')
assert not player_complete(app, 'standaloneosx')
(app / 'Contents/Info.plist').write_bytes(b'metadata')
assert player_complete(app, 'standaloneosx')

apk = scratch / 'Game.apk'
apk.write_bytes(b'not an apk')
assert not player_complete(apk, 'android')
with zipfile.ZipFile(apk, 'w') as package:
    package.writestr('AndroidManifest.xml', b'manifest')
assert player_complete(apk, 'android')

site = scratch / 'webgl'
(site / 'Build').mkdir(parents=True)
(site / 'Build/WebGL.data').write_bytes(b'data')
assert not player_complete(site, 'webgl')
(site / 'index.html').write_bytes(b'html')
assert player_complete(site, 'webgl')

ios = scratch / 'ios'
(ios / 'Unity-iPhone.xcodeproj').mkdir(parents=True)
(ios / 'Unity-iPhone.xcodeproj/project.pbxproj').write_bytes(b'project')
assert not player_complete(ios, 'ios')
(ios / 'Data').mkdir()
(ios / 'Data/Game.data').write_bytes(b'data')
assert player_complete(ios, 'ios')
assert not player_complete(apk, 'unknown')
"""
            result = subprocess.run(
                [sys.executable, "-B", "-c", script], cwd=output, capture_output=True, check=False
            )
            self.assertEqual(0, result.returncode, result.stderr)

    def test_unity_staging_removes_long_editor_cache_paths(self):
        with tempfile.TemporaryDirectory(
            dir=ROOT / "builds/tmp/tests", ignore_cleanup_errors=True
        ) as tmp:
            output = Path(tmp) / "project"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", output, DEFAULT_VERSIONS)
            editor = r"""
import os
import sys
from pathlib import Path

sys.path.insert(0, 'tools/scripts')
from unity_project import staged_project

with staged_project(Path('src/Demo')) as copy:
    path = str(copy)
    assert not path.startswith('\\\\?\\'), 'The Editor needs a normal path.'
    if os.name == 'nt':
        path = '\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path
    cache = Path(path) / 'Library' / ('a' * 100) / ('b' * 100) / 'asset.meta'
    assert len(str(cache)) > 260
    cache.parent.mkdir(parents=True)
    cache.write_text('fixture', encoding='utf-8')
assert not copy.parent.exists()
"""
            check = subprocess.run(
                [sys.executable, "-c", editor], cwd=output, check=False, capture_output=True
            )
            self.assertEqual(0, check.returncode, check.stderr)

    def test_ignore_rules_cover_unity_caches_only(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            ordinary = root / "ordinary"
            generate_repository.build_tree(
                ROOT, ["net-unity", "net-library"], "Demo", ordinary, DEFAULT_VERSIONS
            )
            composition = root / "named"
            named.generate(
                "Demo",
                [("net-unity", "Client"), ("net-unity", "Game"), ("net-library", "Library")],
                composition,
            )
            for repository, projects, real in (
                (ordinary, ("Demo",), "Demo.Core"),
                (composition, ("Client", "Game"), "Library"),
            ):
                subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
                for project in projects:
                    for ignored in ("Assembly-CSharp.csproj", "Library/cache.bin"):
                        result = subprocess.run(
                            ["git", "check-ignore", "-q", f"src/{project}/{ignored}"],
                            cwd=repository,
                            check=False,
                        )
                        self.assertEqual(0, result.returncode, ignored)
                    dockerignore = (repository / ".dockerignore").read_text(encoding="utf-8")
                    self.assertIn(f"src/{project}/[Ll]ibrary", dockerignore)
                    self.assertIn(f"src/{project}/*.csproj", dockerignore)
                for trackable in (f"src/{real}/{real}.csproj", f"tests/{real}/{real}.Tests.csproj"):
                    result = subprocess.run(
                        ["git", "check-ignore", "-q", trackable],
                        cwd=repository,
                        check=False,
                    )
                    self.assertEqual(1, result.returncode, trackable)

    def test_collision_and_mixed_branches_leave_no_destination(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            for index, components in enumerate(
                (
                    [("net-unity", "Client"), ("net-unity", "client")],
                    [("net-unity", "Client"), ("python-library", "Lib")],
                    [("net-unity", "Client"), ("net-apiapp", "Demo")],
                )
            ):
                dest = Path(tmp) / str(index)
                with self.assertRaises(ValueError):
                    named.generate("Demo", components, dest)
                self.assertFalse(dest.exists())
