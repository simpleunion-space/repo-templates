"""Exercise isolation and editor invocation for repeated named Unity projects."""

import base64
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.generators import generate_repository, named
from tools.generators.manifest import DEFAULT_VERSIONS

ROOT = Path(__file__).resolve().parents[1]
UNITY_SCRIPTS = ROOT / "src/net-unity-tmpl/overlay/tools/scripts"
COMPONENTS = [("net-unity", "Client"), ("net-apiapp", "Api"), ("net-unity", "Game")]

EDITOR = """\
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

args = sys.argv[1:]
print(*args, sep="\\n")
print("OUTPUT=" + os.getenv("UNITY_BUILD_OUTPUT", ""))
project = Path(args[args.index("-projectPath") + 1])
assert not (project / "Library").exists()
(project / "editor-wrote-here").touch()
if "-runTests" not in args:
    sys.exit(0)
if "-quit" in args:
    sys.exit(97)
mode = os.getenv("STUB_RESULT", "pass")
if mode in {"missing", "nonzero"}:
    sys.exit(7 if mode == "nonzero" else 0)
passed_case = '<test-case result="Passed"/>'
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
results = Path(args[args.index("-testResults") + 1])
results.write_text(outputs[mode], encoding="utf-8")
"""


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, UNITY_SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", [str(UNITY_SCRIPTS), *sys.path]):
        spec.loader.exec_module(module)
    return module


class UnityLicenseTests(unittest.TestCase):
    def test_editor_override_is_used_for_activation_and_return(self):
        runner = load_script("run-unity")
        result = SimpleNamespace(returncode=0, stdout="")
        with (
            patch.dict(os.environ, {"UNITY_EXECUTABLE": "/fake/Editor With Spaces"}),
            patch.object(runner.Path, "is_file", return_value=False),
            patch.object(runner, "license_command", return_value=result) as command,
        ):
            runner.activate(Path("fixture"), "email", "password", "token")
            self.assertEqual(0, runner.release(Path("fixture"), "email", "password"))
            for call in command.call_args_list:
                self.assertEqual(["/fake/Editor With Spaces", "-batchmode"], call.args[0][:2])

    def test_host_lookup_precedence_and_unicode_path(self):
        host = load_script("compose_environment")
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
            default = Path(tmp) / "Unity_lic.ulf"
            default.write_text("default", encoding="utf-8")
            custom = Path(tmp) / "лицензия Unity.ulf"
            custom.write_text("custom", encoding="utf-8-sig")
            with patch.object(host, "standard_license_paths", return_value=[default]):
                self.assertEqual("default", host.license_contents({}))
                self.assertEqual("from env", host.license_contents({"UNITY_LICENSE": "from env"}))
                env = {"UNITY_LICENSE_FILE": str(custom), "UNITY_LICENSE": "from env"}
                self.assertEqual("custom", host.license_contents(env))
                relative = custom.relative_to(Path.cwd())
                self.assertEqual(
                    "custom", host.license_contents({"UNITY_LICENSE_FILE": str(relative)})
                )
                with self.assertRaisesRegex(ValueError, "Could not read Unity license file"):
                    host.license_contents(
                        {**env, "UNITY_LICENSE_FILE": str(custom.parent / "missing")}
                    )
            with (
                patch.object(host, "standard_license_paths", return_value=[]),
                self.assertRaisesRegex(ValueError, "was not found"),
            ):
                host.license_contents({})
        self.assertEqual({}, host.for_service({"command": ["dotnet", "test"]}, {}))
        service = {"command": ["python3", "tools/scripts/run-unity.py", "tests"]}
        with self.assertRaisesRegex(ValueError, "UNITY_EMAIL"):
            host.for_service(service, {"UNITY_LICENSE": "content"})
        variables = {"UNITY_LICENSE": "content", "UNITY_EMAIL": "test", "UNITY_PASSWORD": "fixture"}
        self.assertEqual(variables, host.for_service(service, variables))

    def test_activation_validation_cleanup_and_exit_code(self):
        runner = load_script("run-unity")
        token = "FF-0000-1111-2222-3333-4444"
        data = base64.b64encode(("::  " + token).encode()).decode()
        ulf = f'<License><DeveloperData Value="{data}"/></License>'
        env = {
            "UNITY_LICENSE": ulf,
            "UNITY_EMAIL": "fixture@example.invalid",
            "UNITY_PASSWORD": "abc",
        }
        self.assertEqual((ulf, env["UNITY_EMAIL"], "abc", token), runner.credentials(env))
        for invalid in ("", "<broken", '<License><DeveloperData Value="!"/></License>'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                runner.credentials({**env, "UNITY_LICENSE": invalid})
        self.assertNotIn(token, runner.sanitized(f"test {token}", runner.credentials(env)))
        with (
            tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp,
            patch.object(runner, "isolated_machine_id"),
            patch.object(runner, "activate") as activate,
            patch.object(runner, "run_task", return_value=7) as run_task,
            patch.object(runner, "release", return_value=2) as release,
            patch.dict(os.environ, env),
        ):
            self.assertEqual(7, runner.main(["build", "Demo", "build-unity.py"], root=Path(tmp)))
            activate.assert_called_once()
            run_task.assert_called_once()
            release.assert_called_once()


class UnityComponentsTest(unittest.TestCase):
    def test_unity_version_defaults_in_regular_and_named_generation(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
            parent = Path(tmp)
            regular, components = parent / "regular", parent / "components"
            generate_repository.build_tree(ROOT, ["net-unity"], "Demo", regular, DEFAULT_VERSIONS)
            named.generate("Demo", [("net-unity", "Game")], components)
            for repository, project in ((regular, "Demo"), (components, "Game")):
                version = repository / "src" / project / "ProjectSettings/ProjectVersion.txt"
                self.assertIn("m_EditorVersion: 6000.3.28f1", version.read_text(encoding="utf-8"))
                receipt = json.loads((repository / "templates.json").read_text(encoding="utf-8"))
                self.assertEqual("6000.3.28f1", receipt["generation"]["versions"]["UnityVersion"])
                for task in ("build", "tests"):
                    compose = (repository / f"tools/docker/{task}.yaml").read_text(encoding="utf-8")
                    self.assertIn(
                        "${UNITY_EDITOR_IMAGE:-unityci/editor:ubuntu-6000.3.28f1-linux-il2cpp-3}",
                        compose,
                    )
                self.assertIn(
                    "${UNITY_BUILD_TARGET:-linux64}",
                    (repository / "tools/docker/build.yaml").read_text(),
                )
            other = parent / "overridden"
            named.generate(
                "Demo",
                [("net-unity", "Game")],
                other,
                DEFAULT_VERSIONS | {"UnityVersion": "6000.3.27f1"},
            )
            for task in ("build", "tests"):
                compose = (other / f"tools/docker/{task}.yaml").read_text(encoding="utf-8")
                self.assertIn("${UNITY_EDITOR_IMAGE:?", compose)

    def test_repeated_unity_guids_services_and_local_contract(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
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
                for task in ("verify", "tests", "build"):
                    text = (output / "tools/docker" / f"{task}.yaml").read_text()
                    script = f"{task}-unity-{name.lower()}"
                    self.assertIn(f"  {script}:\n", text)
                    self.assertIn(f"{script}.py", text)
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
                {"tests/Client/unity-runner.json", "tests/Game/unity-runner.json"} <= paths
            )

    @unittest.skipIf(os.name == "nt", "the executable Python Editor fixture uses a POSIX shebang")
    def test_python_runner_isolates_editor_and_refuses_bad_results(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
            base = Path(tmp)
            output = base / "Проект с пробелом" / "result"
            named.generate("Demo", COMPONENTS, output)
            runner = base / "unity-stub"
            runner.write_text(EDITOR, encoding="utf-8")
            runner.chmod(0o755)
            env = dict(
                os.environ,
                UNITY_EXECUTABLE=str(runner),
                UNITY_BUILD_TARGET="linux64",
                UNITY_RESULTS_ROOT=str(output / ".tmp/unity"),
                TMPDIR=str(base),
            )

            def run(task, name, mode="pass"):
                return subprocess.run(
                    [sys.executable, f"tools/scripts/{task}-unity-{name.lower()}.py"],
                    cwd=output,
                    env={**env, "STUB_RESULT": mode},
                    text=True,
                    capture_output=True,
                    check=False,
                )

            for name in ("Client", "Game"):
                (output / "src" / name / "Library").mkdir()
                tested = run("tests", name)
                self.assertEqual(0, tested.returncode, tested.stdout + tested.stderr)
                self.assertFalse((output / "src" / name / "editor-wrote-here").exists())
                evidence = output / ".tmp/unity" / name / "results.xml"
                self.assertIn(str(evidence), tested.stdout)
                self.assertTrue(evidence.is_file())
                built = run("build", name)
                self.assertEqual(0, built.returncode, built.stdout + built.stderr)
                self.assertNotIn(str(output / "src" / name), built.stdout)
                self.assertFalse((output / "src" / name / "editor-wrote-here").exists())
                self.assertIn(f"{name}.Editor.TemplateBuild.Build", built.stdout)
                self.assertIn(
                    f"OUTPUT={output / 'builds' / name / 'debug/linux64' / (name + '.x86_64')}",
                    built.stdout,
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
                    self.assertEqual(0, run("tests", "Client").returncode)
                    result = run("tests", "Client", mode)
                    self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
                    if mode in {"missing", "nonzero"}:
                        self.assertFalse((output / ".tmp/unity/Client/results.xml").exists())

    def test_collision_and_mixed_branches_leave_no_destination(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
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
