"""Сбор и проверка подтверждений этапов одного локального прогона."""

import json
import os
import re
import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

from tools.generators.release import RETRY_DELAYS, transient_rename_error
from tools.scripts.template_paths import checked_path, portable_path


def save_bytes(path, payload):
    """Replace one local record while tolerating a short-lived Windows file lock."""
    temporary = path.with_name(f".{path.name}-{uuid4().hex[:8]}")
    expected = path.read_bytes() if path.exists() else None
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        for delay in RETRY_DELAYS:
            current = path.read_bytes() if path.exists() else None
            if current != expected or temporary.read_bytes() != payload:
                raise ValueError(f"Check record changed while saving: {path}")
            try:
                os.replace(temporary, path)
                return
            except OSError as error:
                if not temporary.exists() and path.is_file() and path.read_bytes() == payload:
                    return
                if delay is None or not transient_rename_error(error):
                    raise
                time.sleep(delay)
    finally:
        temporary.unlink(missing_ok=True)


def save_json(path, value):
    save_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


_CURRENT_RUN = ContextVar("check_receipts", default=None)


def historical_layout(root):
    """Предыдущие выпуски пишут подтверждения в фиксированные каталоги."""
    script = checked_path(root, ("tools", "scripts", "layout.py"))
    return script.is_file() and "def session_directory(" not in script.read_text(encoding="utf-8")


def evidence_root(root):
    current = _CURRENT_RUN.get()
    if current and current[0] == root:
        return current[1]
    if historical_layout(root):
        return checked_path(root, ("builds", ".work"))
    return root


@contextmanager
def collect_reports(root, area):
    """Ограничить отчёты текущей копией каталога, не затрагивая сгенерированные проекты."""
    token = _CURRENT_RUN.set((root, area))
    try:
        yield
    finally:
        _CURRENT_RUN.reset(token)


def evidence_directory(root, environment):
    """Только папка отдельной попытки может получать технические отчёты."""
    if environment.get("TEMPLATE_EVIDENCE") != "1":
        return root
    relative = environment.get("TEMPLATE_EVIDENCE_DIR", "")
    if not re.fullmatch(r"builds/tmp/e-[0-9a-f]{12}", relative):
        raise ValueError("Invalid TEMPLATE_EVIDENCE_DIR for catalog checks")
    directory = checked_path(root, relative.split("/"))
    if not directory.is_dir():
        raise ValueError("Missing working directory for this check attempt")
    return directory


class CheckProgress:
    """Собрать результаты одного запуска в памяти, без повторного использования проверок."""

    def __init__(self, root, *, validator=None):
        self.validator = validator
        self.root = Path(root)
        self.area = evidence_root(self.root)
        if (self.root / "tools/scripts/layout.py").is_file() and self.area == self.root:
            self.area = checked_path(self.root, ("builds", "tmp", "e-" + uuid4().hex[:12]))
            self.area.mkdir(parents=True)
        self.records = {}

    @staticmethod
    def successful(content):
        lines = content.splitlines()
        statuses = [line for line in lines if line.startswith("Status: ")]
        return statuses in (["Status: **PASS**"], ["Status: **SKIP**"])

    def reports(self):
        return set((self.area / "reports").rglob("report.md"))

    def evidence(self, paths):
        result = {}
        for path in sorted(paths):
            name = path.relative_to(self.area).as_posix()
            path = checked_path(self.area, portable_path(name).parts)
            content = path.read_text(encoding="utf-8")
            if not self.successful(content):
                raise ValueError(f"Unsuccessful check report: {name}")
            result[name] = content
        return result

    def record(self, name, reports, result=None):
        evidence = self.evidence(reports)
        if not evidence:
            raise ValueError(f"No check evidence for {name}")
        entry = {"stage": name, "attempt": uuid4().hex[:12], "reports": evidence, "result": result}
        if self.validator:
            self.validator(name, entry)
        self.records[name] = entry

    def run(self, name, action):
        before = self.reports()
        with collect_reports(self.root, self.area):
            result = action()
        reports = self.reports() - before
        if self.validator is release_evidence:
            reports = scoped_reports(self.area, name, result, reports)
        self.record(name, reports, result)
        return result


def scoped_reports(area, stage, result, reports):
    """Для этапа учитываем только его новые отчёты текущего запуска."""
    required, tasks = required_checks(stage) if stage != "matrix" else ({"Full profile matrix"}, [])
    selected = set()
    if stage == "matrix":
        from tools.generators.profile_sets import selections

        required.update(f"clean up {name}" for name in selections())
    for path in reports:
        parts = path.relative_to(area / "reports").parts
        if parts[0] == "ci" and len(parts) == 3:
            title = path.read_text(encoding="utf-8").partition("\n")[0]
            if title.removeprefix("# ") in required:
                selected.add(path)
        elif (
            (stage == "matrix" and parts[0] in {"profile-matrix", "tests", "catalog-coverage"})
            or (stage.startswith("catalog ") and parts[0] in tasks and len(parts) == 3)
            or (stage.startswith("smoke ") and parts[:2] == ("profile-smoke", result))
        ):
            selected.add(path)
    return selected


def receipt_reports(stage, entry):
    """Reject missing stages, unrelated reports, and ambiguous status or exit lines."""
    if (
        not isinstance(entry, dict)
        or entry.get("stage") != stage
        or not re.fullmatch(r"[a-f0-9]{12}", str(entry.get("attempt", "")))
        or "result" not in entry
        or not isinstance(entry.get("reports"), dict)
        or not entry["reports"]
    ):
        raise ValueError(f"Incomplete release evidence for {stage}")
    for path, content in entry["reports"].items():
        if not isinstance(path, str):
            raise TypeError("Invalid evidence path")
        parts = portable_path(path).parts
        if len(parts) < 4 or parts[0] != "reports" or parts[-1] != "report.md":
            raise ValueError(f"Unexpected evidence path for {stage}: {path}")
        if not isinstance(content, str) or not CheckProgress.successful(content):
            raise ValueError(f"Invalid check result for {stage}: {path}")
        yield parts, content


def require_task(task, text, expected=("PASS", 0)):
    status, code = expected
    lines = text.splitlines()
    if (
        lines[0] != f"# {task}"
        or [line for line in lines if line.startswith("Status:")] != [f"Status: **{status}**"]
        or [line for line in lines if line.startswith("Exit code:")] != [f"Exit code: {code}"]
    ):
        raise ValueError(f"Expected {task} {status} with exit code {code}")


def require_coverage(content):
    if (
        not content.startswith("# Catalog Python coverage\n")
        or "Status: **PASS**" not in content.splitlines()
    ):
        raise ValueError("Invalid catalog coverage report")
    for field in ("Lines", "Branches"):
        number = re.findall(rf"(?m)^{field}: (\d+(?:\.\d+)?)%$", content)
        if len(number) != 1 or not 50 <= float(number[0]) <= 100:
            raise ValueError(f"Missing or insufficient coverage: {field}")


MANDATORY_STAGES = {
    "inventory": {"Verify tracked catalog files"},
    "whitespace": {"Committed whitespace"},
    "native": {
        "generate on native host",
        "verify generated receipt",
        "native Make portability tests",
        "native updater portability tests",
        "native generator path tests",
    },
    "catalog verify": {"Catalog verify"},
    "catalog build": {"Catalog build"},
    "wheel": {
        "Build wheel check image",
        "Catalog wheel check",
        "build Python wheel",
        "install Python wheel",
        "import installed Python tools",
    },
    "browser": {
        "Build browser check image",
        "Catalog browser check",
        "Documentation browser checks",
    },
}


def required_checks(stage):
    """Describe the expected CI records independently of the files that happened to appear."""
    from tools.checks import ci_checks

    if stage in MANDATORY_STAGES:
        tasks = [stage.split()[1]] if stage.startswith("catalog ") else []
        return MANDATORY_STAGES[stage], tasks
    if not stage.startswith("smoke "):
        raise ValueError(f"Unknown release stage: {stage}")
    label = stage.removeprefix("smoke ")
    has_runtime = ci_checks.PROFILE_SMOKE.get(label.split()[0], (None, {}))[1]
    actions = ["verify", "build", "tests"] if has_runtime else ["verify", "tests"]
    names = {f"{action} {label}" for action in ("generate", *actions, "clean up")}
    if has_runtime:
        names.update((f"Fresh runtime images {label}", f"stop {label}", f"check {label} cleanup"))
        for mode in ("local", "local_docker"):
            for action in (
                "start {} {}",
                "stop {} {}",
                "check {} runtime {}",
                "check {} shutdown {}",
            ):
                names.add(action.format(label, mode))
    return names, actions


def release_evidence(stage, entry):
    from tools.checks import profile_matrix as matrix

    reports = list(receipt_reports(stage, entry))
    if stage == "matrix":
        titles = set()
        for parts, content in reports:
            if "Status: **PASS**" not in content.splitlines() and (
                parts[1] != "profile-matrix" or len(parts) != 8
            ):
                raise ValueError("Unexpected skipped matrix requirement")
            titles.add(content.splitlines()[0])
        if "# Full profile matrix" not in titles:
            raise ValueError("Missing full matrix invocation")
        summary = [text for p, text in reports if p[1] == "profile-matrix" and len(p) == 4]
        if len(summary) != 1:
            raise ValueError("Expected one matrix summary")
        if [line for line in summary[0].splitlines() if line.startswith("Exit code:")] != [
            "Exit code: 0"
        ]:
            raise ValueError("Invalid profile matrix exit code")
        matrix.validate_matrix(summary[0], reports)
        return

    required, expected_tasks = required_checks(stage)
    titles = []
    actual = []
    projects = set()
    for parts, content in reports:
        if "Status: **PASS**" not in content.splitlines():
            raise ValueError(f"Mandatory release stage skipped: {stage}")
        if parts[1] == "ci" and len(parts) == 4:
            titles.append(content.splitlines()[0].removeprefix("# "))
        elif stage.startswith("smoke ") and parts[1] == "profile-smoke" and len(parts) == 6:
            projects.add(parts[2])
            require_task(parts[3], content)
            actual.append(parts[3])
        elif stage.startswith("catalog ") and len(parts) == 4:
            require_task(parts[1], content)
            actual.append(parts[1])
        else:
            raise ValueError(f"Invalid report for {stage}: {'/'.join(parts)}")
    if (
        len(projects) > 1
        or (projects and entry["result"] is not None and projects != {entry["result"]})
        or Counter(titles) != Counter(required)
        or Counter(actual) != Counter(expected_tasks)
    ):
        raise ValueError(f"Incomplete or unrelated reports for {stage}")


def verified_checks(records, expected):
    if not isinstance(records, dict) or set(records) != expected:
        raise ValueError("Missing mandatory prepared release checks")
    seen = set()
    attempts = set()
    for stage, record in records.items():
        release_evidence(stage, record)
        if seen.intersection(record["reports"]) or record["attempt"] in attempts:
            raise ValueError(f"Duplicate evidence or attempt for {stage}")
        seen.update(record["reports"])
        attempts.add(record["attempt"])
