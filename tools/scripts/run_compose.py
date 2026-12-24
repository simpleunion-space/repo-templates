"""Run Compose and local profile tasks and record a Markdown report."""

import argparse
import ctypes
import json
import os
import re
import signal
import stat
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from ctypes import wintypes
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

SERVICE_ROLE = "io.repo-template.role"
SKIP = 77
DEFAULT_TIMEOUT = 3600


def command_timeout(env, variable="TEMPLATE_TASK_TIMEOUT", default=DEFAULT_TIMEOUT):
    value = env.get(variable, str(default))
    if not value.isascii() or not value.isdecimal() or not int(value):
        raise ValueError(f"{variable} must be a positive number of seconds.")
    return int(value)


class JobLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class JobIoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]


class JobExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JobLimits),
        ("IoInfo", JobIoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


class WindowsJob:
    """Own descendants even after the initial process has exited."""

    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.handle = None

    def function(self, name, result, *arguments):
        function = getattr(self.kernel, name)
        function.restype = result
        function.argtypes = arguments
        return function

    def __enter__(self):
        create = self.function(
            "CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR
        )
        self.handle = create(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = JobExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            configure = self.function(
                "SetInformationJobObject",
                wintypes.BOOL,
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            )
            if not configure(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            self.close()
            raise
        return self

    def close_handle(self, handle):
        close = self.function("CloseHandle", wintypes.BOOL, wintypes.HANDLE)
        if not close(handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle is not None:
            self.close_handle(self.handle)
            self.handle = None

    def __exit__(self, *_):
        self.close()

    def start(self, pid):
        # A suspended process cannot launch a child before it joins the job.
        open_process = self.function(
            "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
        )
        handle = open_process(0x0101, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            assign = self.function(
                "AssignProcessToJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE
            )
            if not assign(self.handle, handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.close_handle(handle)

        # Popen closes the primary thread handle. Reopen that suspended thread
        # using the documented thread snapshot and ResumeThread APIs.
        snapshot = self.function(
            "CreateToolhelp32Snapshot", wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD
        )(0x00000004, 0)  # TH32CS_SNAPTHREAD
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            arguments = (wintypes.HANDLE, ctypes.POINTER(ThreadEntry))
            first = self.function("Thread32First", wintypes.BOOL, *arguments)
            following = self.function("Thread32Next", wintypes.BOOL, *arguments)
            available = first(snapshot, ctypes.byref(entry))
            while available and entry.th32OwnerProcessID != pid:
                available = following(snapshot, ctypes.byref(entry))
            if not available:
                raise OSError(f"Suspended command has no primary thread: PID {pid}")
            thread = self.function(
                "OpenThread", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
            )(0x0002, False, entry.th32ThreadID)  # THREAD_SUSPEND_RESUME
            if not thread:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                resume = self.function("ResumeThread", wintypes.DWORD, wintypes.HANDLE)
                if resume(thread) == 0xFFFFFFFF:
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                self.close_handle(thread)
        finally:
            self.close_handle(snapshot)


def stop_process_group(process):
    """Stop a POSIX session even when its leader has exited."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


@contextmanager
def process_tree(args, **options):
    """Start a command in an owned process tree and supply its cancellation callback."""
    if os.name == "nt":
        with WindowsJob() as job:
            # CREATE_SUSPENDED prevents the child of Popen from escaping the job.
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000004
            with subprocess.Popen(args, creationflags=flags, **options) as process:
                try:
                    job.start(process.pid)
                except BaseException:
                    process.kill()
                    raise
                try:
                    yield process, job.close
                finally:
                    job.close()
        return
    with subprocess.Popen(args, start_new_session=True, **options) as process:
        stopped = False

        def stop():
            nonlocal stopped
            if not stopped:
                stopped = True
                stop_process_group(process)

        try:
            yield process, stop
        except BaseException:
            stop()
            raise


def run_command(args, *, env=None, cwd=None, timeout=None, check=False, stdout=None, stderr=None):
    """Run a bounded command, cleaning its process tree on cancellation."""
    timeout = command_timeout(os.environ if env is None else env) if timeout is None else timeout
    with process_tree(args, cwd=cwd, env=env, stdout=stdout, stderr=stderr) as (process, stop):
        try:
            output, error = process.communicate(timeout=timeout)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            stop()
            # Do not wait indefinitely for inherited output handles.
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
            process.wait(timeout=15)
            raise
        result = subprocess.CompletedProcess(args, process.returncode, output, error)
        if check:
            result.check_returncode()
        return result


def compose_plan(config):
    """Find services invoked directly and leave dependencies to Compose."""
    if not isinstance(config, dict) or not isinstance(config.get("services"), dict):
        raise TypeError("Compose configuration must contain a services mapping.")
    services = config["services"]
    if not services:
        raise ValueError("Compose configuration has no services.")
    roles = {}
    dependencies = {}
    for name, details in services.items():
        if not isinstance(details, dict) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ValueError(f"Invalid Compose service: {name}")
        labels = details.get("labels", {})
        if not isinstance(labels, dict):
            raise TypeError(f"Invalid labels for Compose service: {name}")
        if SERVICE_ROLE in labels:
            role = labels[SERVICE_ROLE]
            if role not in {"task", "helper"}:
                raise ValueError(f"Invalid {SERVICE_ROLE} for Compose service: {name}")
            roles[name] = role
        depends_on = details.get("depends_on", {})
        if isinstance(depends_on, list):
            depends_on = {dependency: {} for dependency in depends_on}
        if not isinstance(depends_on, dict):
            raise TypeError(f"Invalid dependencies for Compose service: {name}")
        for dependency, settings in depends_on.items():
            if not isinstance(dependency, str) or dependency not in services:
                raise ValueError(f"Unexpected Compose dependency: {dependency}")
            if not isinstance(settings, dict):
                raise TypeError(f"Invalid settings for Compose dependency: {dependency}")
        dependencies[name] = depends_on
    prerequisites = {dependency for entry in dependencies.values() for dependency in entry}
    tasks = (
        [service for service in services if roles.get(service) == "task"]
        if roles
        else [service for service in services if service not in prerequisites]
    )
    if not tasks:
        raise ValueError("No Compose task services were found.")
    if roles and any(task in prerequisites for task in tasks):
        raise ValueError(
            "A Compose task cannot also be a dependency. Mark the dependency as helper."
        )

    def task_dependencies(task):
        required, completed, healthy, visited = set(), set(), set(), set()

        def collect(service):
            if service in visited:
                return
            visited.add(service)
            for dependency, settings in dependencies[service].items():
                if not settings.get("required", True):
                    continue
                required.add(dependency)
                if settings.get("condition") == "service_completed_successfully":
                    completed.add(dependency)
                elif settings.get("condition") == "service_healthy":
                    healthy.add(dependency)
                collect(dependency)

        collect(task)
        if completed & healthy:
            raise ValueError(f"Incompatible Compose helper conditions for {task}.")
        return required, completed, healthy

    checks = {task: task_dependencies(task) for task in tasks}
    build_args = ["--with-dependencies", *tasks] if roles else []
    return checks, build_args, any(dependencies[task] for task in tasks)


def compose_status(command, env, *, cwd=None, timeout=None):
    result = run_command(
        [*command, "ps", "--all", "--format", "json"],
        env=env,
        cwd=cwd,
        timeout=timeout,
        check=True,
        stdout=subprocess.PIPE,
    )
    output = result.stdout.strip()
    return (
        json.loads(output)
        if output.startswith(b"[")
        else [json.loads(line) for line in output.splitlines()]
    )


def inspect_dependencies(command, env, required, completed, healthy):
    """Reject failed helper containers and check that one-off helpers completed."""
    containers = compose_status(command, env)
    successful = set()
    for container in containers:
        service = container["Service"]
        if service not in required:
            continue
        state = container["State"]
        if state in {"exited", "dead"} and container["ExitCode"]:
            raise ValueError(f"Compose helper {service} exited with code {container['ExitCode']}.")
        if service in completed:
            if state != "exited":
                raise ValueError(f"Compose helper {service} did not complete successfully.")
        elif state != "running":
            raise ValueError(f"Compose helper {service} is not running: {state}.")
        elif service in healthy and container.get("Health") != "healthy":
            raise ValueError(f"Compose helper {service} is not healthy.")
        successful.add(service)
    if missing := required - successful:
        raise ValueError("Required Compose helpers are missing: " + ", ".join(sorted(missing)))


def execute_tasks(command, checks, env, *, offline):
    reasons = []
    outcomes = []
    flags = ("--pull", "never") if offline else ()
    for service, (required, completed, healthy) in checks.items():
        # Give even dependency-free one-offs a handle when the Compose client is cancelled.
        name = f"template-task-{uuid4().hex}"
        try:
            result = run_command(
                [*command, "run", *flags, "--rm", "--name", name, service], env=env
            )
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            try:
                run_command(
                    ["docker", "container", "rm", "--force", name],
                    env=env,
                    timeout=30,
                    check=True,
                    stderr=subprocess.PIPE,
                )
            except (OSError, subprocess.SubprocessError) as error:
                print(f"Check cleanup for cancelled container {name}: {error}", file=sys.stderr)
            raise
        if result.returncode == SKIP:
            if Path("tools/scripts/run_unit_tests.py").is_file() and service == "tests":
                reason = "No applicable project tests. Add tests or configure TESTS_COMPOSE_FILE."
            else:
                reason = f"Compose task {service} reported no applicable checks (exit {SKIP})."
            print(f"SKIP: {reason}")
            reasons.append(reason)
            outcomes.append("SKIP")
        else:
            result.check_returncode()
            outcomes.append("PASS")
            reasons.append(f"Compose task {service} completed.")
        if required:
            inspect_dependencies(command, env, required, completed, healthy)
    return outcomes, reasons


def offline_override(command, config, env):
    """Keep the original image references and disable builds and pulls for every service."""
    services = config["services"]
    prefix = config.get("name", "repo-template")
    separator = "-"
    if any("build" in details and not details.get("image") for details in services.values()):
        variables = run_command(
            [*command, "config", "--environment"],
            env=env,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout.decode("utf-8")
        for line in variables.splitlines():
            key, _, value = line.partition("=")
            if key == "COMPOSE_COMPATIBILITY" and value.lower() in {"1", "t", "true"}:
                separator = "_"
    lines = ["services:"]
    for service, details in services.items():
        lines.extend((f"  {json.dumps(service)}:", "    pull_policy: never"))
        image = details.get("image")
        if "build" in details:
            lines.append("    build: !reset null")
            image = image or f"{prefix}{separator}{service}"
        if image:
            lines.append(f"    image: {json.dumps(image)}")
    return "\n".join(lines) + "\n"


def task_environment(root, env):
    """Keep host credentials out of Compose interpolation and workspace mounts."""
    settings = {
        key: value
        for key, value in env.items()
        if key.upper()
        not in {
            "COMPOSE_ENV_FILES",
            "PUBLISH_ENV_FILE",
            "UNITY_ENV_FILE",
            "UNITY_SERVICE_ACCOUNT_ID",
            "UNITY_SERVICE_ACCOUNT_SECRET",
            "GITHUB_TOKEN",
            "REPO_RELEASE_TOKEN",
            "GITHUB_API_TOKEN",
            "GITVERSE_API_TOKEN",
        }
    }
    settings["COMPOSE_DISABLE_ENV_FILE"] = "1"
    # A nested file mount under a read-only bind needs an existing mount point.
    # Without a dotenv, bind the placeholder to itself, never create a host .env.
    try:
        info = (root / ".env").lstat()
    except FileNotFoundError:
        settings["TEMPLATE_DOTENV_MASK"] = ".dockerignore"
    else:
        if not stat.S_ISREG(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("The root .env must be a regular file, not a link.")
        settings["TEMPLATE_DOTENV_MASK"] = ".env"
    return settings


def run_file(compose_file, env, *, build_images):
    env = task_environment(Path.cwd(), env)
    fresh_build = env.get("TEMPLATE_FRESH_BUILD", "0")
    if fresh_build not in {"0", "1"}:
        raise ValueError("TEMPLATE_FRESH_BUILD must be 0 or 1.")
    command = ["docker", "compose", "-f", compose_file]
    result = run_command(
        [*command, "config", "--format", "json"],
        env=env,
        check=True,
        stdout=subprocess.PIPE,
    )
    config = json.loads(result.stdout)
    checks, build_args, isolated = compose_plan(config)
    with ExitStack() as stack:
        if not build_images:
            scratch = scratch_directory()
            scratch.mkdir(exist_ok=True)
            temporary = stack.enter_context(
                TemporaryDirectory(prefix="offline-compose-", dir=scratch)
            )
            override = Path(temporary).resolve() / "offline.yaml"
            override.write_text(offline_override(command, config, env), encoding="utf-8")
            command.extend(("-f", str(override)))
        if isolated:
            # Dependencies get a dedicated project so cleanup cannot stop another run or the local stack.
            project = config.get("name", "repo-template")[:32] + "-check-" + uuid4().hex[:12]
            command.extend(("-p", project))
        try:
            if build_images:
                flags = ("--pull", "--no-cache") if fresh_build == "1" else ()
                run_command([*command, "build", *flags, *build_args], env=env, check=True)
            return execute_tasks(command, checks, env, offline=not build_images)
        finally:
            if isolated:
                failed = sys.exc_info()[0] is not None
                flags = ("--rmi", "local") if build_images else ()
                try:
                    run_command(
                        [*command, "down", *flags],
                        env=env,
                        check=True,
                        timeout=120,
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    if not failed:
                        raise
                    print(f"Compose cleanup failed: {exc}", file=sys.stderr)


def task_files(task):
    if task == "verify":
        extra = os.environ.get("VERIFY_EXTRA_COMPOSE_FILE")
        return ["tools/docker/verify.yaml", *([extra] if extra else [])]
    variable = f"{task.upper()}_COMPOSE_FILE"
    return [os.environ.get(variable) or f"tools/docker/{task}.yaml"]


def scratch_directory():
    from tools.scripts.layout import workspace

    return workspace(Path.cwd())


def report_directory(task):
    from tools.scripts.layout import migrate
    from tools.scripts.template_paths import checked_path

    root = Path.cwd()
    migrate(root)
    if os.environ.get("TEMPLATE_EVIDENCE") == "1":
        from tools.checks.check_progress import evidence_directory

        area = evidence_directory(root, os.environ)
        folder = checked_path(area, ("reports", task, uuid4().hex))
        folder.mkdir(parents=True)
        return folder
    checked_path(root, ("reports", task + ".md"))
    return None


def write_report(folder, task, text, *, root=None):
    from tools.scripts.layout import latest
    from tools.scripts.template_paths import checked_path

    root = root or Path.cwd()
    if task == "build":
        manifest = checked_path(root, ("builds", "catalog", "repo-templates-catalog-manifest.json"))
        if manifest.is_file():
            try:
                content = json.loads(manifest.read_text(encoding="utf-8"))
                version = content["version"]
            except (OSError, TypeError, ValueError, KeyError):
                version = "unknown (manifest unreadable)"
            text += f"\nSaved catalog version: {version}\n"
        else:
            text += "\nSaved catalog version: none\n"
        text += f"\nConfiguration: {os.environ.get('CONFIG', 'Debug')}\n"
    if folder:
        (folder / "report.md").write_text(text, encoding="utf-8")
    if task == "tests" and folder is None and "Status: **PASS**" in text.splitlines():
        coverage = checked_path(root, ("reports", "logs", "coverage.md"))
        if coverage.is_file():
            text += "\n[Покрытие каталога](logs/coverage.md) · [JSON](logs/coverage.json)\n"
    latest(root, task, text)


def main(argv=None):
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("verify", "build", "tests"))
    task = parser.parse_args(argv).task
    files = task_files(task)
    has_native = Path(__file__).with_name("native_tasks.py").is_file()
    local = has_native and task != "verify"
    try:
        report_dir = report_directory(task)
    except (OSError, ValueError) as error:
        print(f"Cannot create a Markdown report at reports/{task}.md: {error}", file=sys.stderr)
        return 1

    code = 1
    outcomes = []
    inapplicable = False
    reasons = []
    try:
        env = os.environ.copy()
        if has_native:
            import native_tasks

        if (
            local
            and files == [f"tools/docker/{task}.yaml"]
            and not native_tasks.has_compose_tasks()
        ):
            files = []
        if task == "build":
            if files and not Path(files[0]).is_file():
                inapplicable = files[0] == "tools/docker/build.yaml"
                message = (
                    "Not applicable: this profile has no build artifact."
                    if inapplicable
                    else f"Build Compose file is missing: {files[0]}"
                )
                print(message, file=sys.stderr)
                reasons.append(message)
                code = 2
                return code
            configuration = env.get("CONFIG", "Debug")
            if configuration not in {"Debug", "Release"}:
                raise ValueError("CONFIG must be Debug or Release.")
            try:
                output = Path("builds").lstat()
            except FileNotFoundError:
                pass
            else:
                attributes = getattr(output, "st_file_attributes", 0)
                if (
                    not stat.S_ISDIR(output.st_mode)
                    or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError("Build output must be a real directory: builds")
            env["TEMPLATE_BUILD_CONFIGURATION"] = configuration
            env["TEMPLATE_BUILD_OUTPUT"] = "builds"
        verify_build = env.get("VERIFY_BUILD", "1")
        if task == "verify" and verify_build not in {"0", "1"}:
            raise ValueError("VERIFY_BUILD must be 0 or 1.")
        build_images = task != "verify" or verify_build == "1"
        if task == "tests" or not build_images:
            scratch_directory()
        if task == "tests":
            from tools.scripts.template_paths import checked_path

            checked_path(Path.cwd(), ("reports", "logs")).mkdir(parents=True, exist_ok=True)
        compose_env = native_tasks.compose_environment(env) if has_native else env
        with ExitStack() as stack:
            if task == "tests":
                from tools.scripts.layout import test_mounts

                stack.enter_context(test_mounts(Path.cwd()))
            for compose_file in files:
                file_outcomes, file_reasons = run_file(
                    compose_file, compose_env, build_images=build_images
                )
                outcomes.extend(file_outcomes)
                reasons.extend(file_reasons)
        if local:
            reasons.extend(native_tasks.run(task, env, run_id=report_dir.name))
            outcomes.append("PASS")
        if "SKIP" in outcomes and (task == "verify" or "PASS" in outcomes):
            raise ValueError("An obligatory task was skipped; the overall result is incomplete.")
        code = 0
    except subprocess.CalledProcessError as exc:
        print(f"Task failed: {exc}", file=sys.stderr)
        reasons.append(f"Command failed with exit code {exc.returncode}.")
        code = exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except subprocess.TimeoutExpired as exc:
        message = f"Task exceeded its {exc.timeout:g}-second timeout."
        print(message, file=sys.stderr)
        reasons.append(message)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        print(f"Task failed: {exc}", file=sys.stderr)
        reasons.append(str(exc))
    except KeyboardInterrupt:
        code = 130
    finally:
        status = (
            "SKIP" if inapplicable else "FAIL" if code else "PASS" if "PASS" in outcomes else "SKIP"
        )
        notes = "".join(f"\n- {reason}" for reason in reasons)
        try:
            write_report(
                report_dir,
                task,
                f"# {task}\n\nStatus: **{status}**\n\nExit code: {code}\n{notes}\n",
            )
        except OSError as error:
            print(f"{task}: {status}; cannot write Markdown report: {error}", file=sys.stderr)
            code = code or 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
