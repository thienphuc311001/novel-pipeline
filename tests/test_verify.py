"""Regression tests for the ``verify.py`` smoke-check signal.

Spec/plan: ``intent/verify-smoke-check``. The numeral checker, ``main()`` and the
real ``__main__`` entry point stay real; faults are injected only into the
converter at the place the checker looks it up (``chapters.chinese_to_int``).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import chapters
import chapters.numerals
import verify

REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFY_PATH = REPO_ROOT / "verify.py"
ORIGINAL_CONVERTER = chapters.chinese_to_int

# Literal expectations, defined independently of the production checker.
CASES = (
    ("九十八", 98),
    ("一百零五", 105),
    ("两万三千", 23000),
    ("一二", None),
    ("十十", None),
)
EXPECTED = dict(CASES)
INPUTS = tuple(text for text, _ in CASES)

# One wrong position per case: numeric drift, numeric -> None and None -> numeric.
MISMATCHES = (
    ("九十八", 97),
    ("一百零五", 104),
    ("两万三千", 22999),
    ("一二", 12),
    ("十十", 20),
    ("九十八", None),
)

OTHER_CHECKS = ("test_imports", "test_chapter_detection", "test_chunking")
SENTINEL = -987654321
CHILD_TIMEOUT = 30
NETWORK_BLOCKED = "SMOKE_NETWORK_BLOCKED"

D3_SUCCESS = "Smoke checks reported success. Full application validation was not performed."
D3_FAILURE = "One or more smoke checks failed. Review the results above."
D3_COUNT = "Smoke checks reporting success: {passed}/{total}"

_NUMERAL_LINE = re.compile(
    r"^\s*(?P<mark>[✓✗]) chinese_to_int\('(?P<text>[^']*)'\) = (?P<actual>.*) \(expected (?P<expected>.*)\)$"
)
_SUMMARY_LINE = re.compile(
    r"^(?:Results: (\d+)/(\d+) tests passed|Smoke checks reporting success: (\d+)/(\d+))$"
)
_READINESS_CLAIM = re.compile(r"(?i)\bapplication is ready\b")


class HarnessError(RuntimeError):
    """Test-harness or isolation failure; never evidence about verify.py itself."""


# Child-process bootstrap installed as a temporary ``sitecustomize`` (plan §6, option A).
GUARD_SOURCE = r'''"""Test-only bootstrap: network guard and __main__ observer for verify.py."""
import os
import sys

try:
    import atexit
    import json
    import socket

    _expected_verify = os.path.realpath(os.environ["SMOKE_EXPECTED_VERIFY"])
    _attempts = [0]

    def _blocked(*args, **kwargs):
        _attempts[0] += 1
        raise RuntimeError("SMOKE_NETWORK_BLOCKED")

    socket.socket.connect = _blocked
    socket.socket.connect_ex = _blocked
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked

    def _guard_active():
        return (
            socket.socket.connect is _blocked
            and socket.socket.connect_ex is _blocked
            and socket.create_connection is _blocked
            and socket.getaddrinfo is _blocked
        )

    if not _guard_active():
        raise RuntimeError("guard binding self-check failed")

    _probes = 0
    for _probe in (
        lambda sock: sock.connect(("127.0.0.1", 9)),
        lambda sock: sock.connect_ex(("127.0.0.1", 9)),
        lambda sock: socket.create_connection(("127.0.0.1", 9), timeout=1),
        lambda sock: socket.getaddrinfo("localhost", 9),
    ):
        _sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            _probe(_sock)
        except RuntimeError as exc:
            if str(exc) == "SMOKE_NETWORK_BLOCKED":
                _probes += 1
        finally:
            _sock.close()
    if _probes != 4 or _attempts[0] != 4:
        raise RuntimeError(f"guard probes blocked {_probes}/4")
    _attempts[0] = 0

    _observed = {"main_calls": 0, "main_return": None}

    def _profile(frame, event, arg):
        if event != "call" and event != "return":
            return
        code = frame.f_code
        if code.co_name != "main" or frame.f_globals.get("__name__") != "__main__":
            return
        if os.path.realpath(code.co_filename) != _expected_verify:
            return
        if event == "call":
            _observed["main_calls"] += 1
        else:
            _observed["main_return"] = arg

    def _report():
        sys.setprofile(None)
        returned = _observed["main_return"]
        plain_int = isinstance(returned, int) and not isinstance(returned, bool)
        chapters_module = sys.modules.get("chapters")
        record = {
            "main_calls": _observed["main_calls"],
            "main_return_type": type(returned).__name__,
            "main_return_value": returned if plain_int else repr(returned),
            "network_attempts": _attempts[0],
            "guard_active": _guard_active(),
            "chapters_file": getattr(chapters_module, "__file__", None),
            "config_dir": os.environ.get("NOVEL_PIPELINE_CONFIG_DIR"),
        }
        print("SMOKE_OBSERVATION " + json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)

    atexit.register(_report)
    sys.setprofile(_profile)
    print("SMOKE_GUARD_READY", file=sys.stderr, flush=True)
    print(f"SMOKE_GUARD_PROBES={_probes}", file=sys.stderr, flush=True)
except Exception as exc:
    try:
        print(f"SMOKE_HARNESS_SETUP_FAILED {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    finally:
        os._exit(78)
'''

# Inline ``-c`` launcher: patch the converter inside the child, then run the real
# file as ``__main__`` so its own guard calls ``sys.exit(main())``.
LAUNCHER_SOURCE = r'''import sys

SENTINEL = -987654321
try:
    import runpy
    from pathlib import Path

    verify_path = Path(sys.argv[1]).resolve()
    root = verify_path.parent
    sys.path.insert(0, str(root))
    import chapters

    if Path(chapters.__file__).resolve().parent.parent != root:
        raise RuntimeError("chapters imported from outside the execution root")
    _original = chapters.chinese_to_int

    def _injected(text, *args, **kwargs):
        if text == "九十八":
            return SENTINEL
        return _original(text, *args, **kwargs)

    chapters.chinese_to_int = _injected
    sys.argv = [str(verify_path)]
    print("SMOKE_INJECTION_READY", file=sys.stderr, flush=True)
except Exception as exc:
    print(f"SMOKE_HARNESS_SETUP_FAILED {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    sys.exit(78)

try:
    runpy.run_path(str(verify_path), run_name="__main__")
except Exception as exc:
    print(f"SMOKE_HARNESS_RUN_FAILED {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    sys.exit(79)
'''


@dataclass
class MainRun:
    rc: object
    stdout: str
    stderr: str
    ledger: list
    converter: mock.Mock
    checks: dict

    def describe(self) -> str:
        return (f"main() returned {self.rc!r}; calls={self.ledger}\n"
                f"--- stdout\n{self.stdout}--- stderr\n{self.stderr}")


@dataclass
class ChildRun:
    returncode: object
    stdout: str
    stderr: str
    observation: dict
    temp_dir: Path

    def describe(self) -> str:
        return (f"process returncode={self.returncode!r}; observation={self.observation}\n"
                f"--- stdout\n{self.stdout}--- stderr\n{self.stderr}")


def _responses(overrides: dict | None = None) -> dict:
    return {**EXPECTED, **(overrides or {})}


def _converter_double(ledger: list, responses: dict, raise_on: str | None = None) -> mock.Mock:
    def convert(text):
        ledger.append(f"convert:{text}")
        if text == raise_on:
            raise RuntimeError("synthetic converter failure")
        return responses[text]

    return mock.Mock(side_effect=convert)


def _check_double(ledger: list, name: str, outcome) -> mock.Mock:
    def run():
        ledger.append(name)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return mock.Mock(side_effect=run)


def _expected_ledger(converted=INPUTS) -> list:
    return ["test_imports", *(f"convert:{text}" for text in converted),
            "test_chapter_detection", "test_chunking"]


def _expected_numeral_lines(actuals: dict) -> list:
    return [("✓" if actuals[text] == expected else "✗", text, str(actuals[text]), str(expected))
            for text, expected in CASES]


def _numeral_lines(stdout: str) -> list:
    return [match.group("mark", "text", "actual", "expected")
            for line in stdout.splitlines() if (match := _NUMERAL_LINE.match(line))]


def _summary_counts(stdout: str) -> tuple[int, int]:
    """Return (passed, total) from the single summary count line, baseline or D3 label."""
    matches = [match for line in stdout.splitlines() if (match := _SUMMARY_LINE.match(line.strip()))]
    if len(matches) != 1:
        raise AssertionError(f"expected exactly one summary count line, found {len(matches)}:\n{stdout}")
    passed, total = (group for group in matches[0].groups() if group is not None)
    return int(passed), int(total)


def _child_env(temp_dir: Path, guard_dir: Path) -> dict:
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE"):
        env.pop(name, None)
    env.update(
        PYTHONPATH=str(guard_dir),
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
        NOVEL_PIPELINE_CONFIG_DIR=str(temp_dir / "config"),
        QT_QPA_PLATFORM="offscreen",
        SMOKE_EXPECTED_VERIFY=str(VERIFY_PATH),
    )
    return env


def _child_observation(proc: subprocess.CompletedProcess, *, inject_mismatch: bool,
                       temp_dir: Path) -> dict:
    """Validate harness markers; anything missing is a HarnessError, not a test verdict."""
    lines = proc.stderr.splitlines()
    if proc.returncode in (78, 79) or any(
            line.startswith(("SMOKE_HARNESS_SETUP_FAILED", "SMOKE_HARNESS_RUN_FAILED")) for line in lines):
        raise HarnessError(f"child harness failed (returncode {proc.returncode}):\n{proc.stderr}")
    if "SMOKE_GUARD_READY" not in lines or "SMOKE_GUARD_PROBES=4" not in lines:
        raise HarnessError(f"network guard bootstrap was not loaded/probed:\n{proc.stderr}")
    if inject_mismatch and "SMOKE_INJECTION_READY" not in lines:
        raise HarnessError(f"child fault injection was not installed:\n{proc.stderr}")
    records = [line[len("SMOKE_OBSERVATION "):] for line in lines if line.startswith("SMOKE_OBSERVATION ")]
    if len(records) != 1:
        raise HarnessError(f"expected one SMOKE_OBSERVATION record, found {len(records)}:\n{proc.stderr}")
    try:
        observation = json.loads(records[0])
    except json.JSONDecodeError as exc:
        raise HarnessError(f"unreadable SMOKE_OBSERVATION record: {records[0]!r}") from exc
    if observation["network_attempts"] != 0 or observation["guard_active"] is not True:
        raise HarnessError(f"child network isolation failed: {observation}")
    chapters_file = observation["chapters_file"]
    if chapters_file is not None and not Path(chapters_file).resolve().is_relative_to(REPO_ROOT):
        raise HarnessError(f"child imported chapters outside {REPO_ROOT}: {chapters_file}")
    if observation["config_dir"] != str(temp_dir / "config"):
        raise HarnessError(f"child config was not isolated: {observation['config_dir']}")
    return observation


def _run_verify_child(*, inject_mismatch: bool) -> ChildRun:
    """Run the real verify.py in a bounded child under the temporary guard bootstrap."""
    try:
        compile(GUARD_SOURCE, "sitecustomize.py", "exec")
        compile(LAUNCHER_SOURCE, "<verify-launcher>", "exec")
    except SyntaxError as exc:
        raise HarnessError(f"harness source does not compile: {exc}") from exc
    if inject_mismatch:
        command = [sys.executable, "-B", "-c", LAUNCHER_SOURCE, str(VERIFY_PATH)]
    else:
        command = [sys.executable, "-B", str(VERIFY_PATH)]
    with tempfile.TemporaryDirectory(prefix="verify-smoke-") as tmp:
        temp_dir = Path(tmp)
        guard_dir = temp_dir / "bootstrap"
        guard_dir.mkdir()
        (guard_dir / "sitecustomize.py").write_text(GUARD_SOURCE, encoding="utf-8")
        try:
            proc = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", errors="strict",
                check=False, timeout=CHILD_TIMEOUT, cwd=REPO_ROOT, env=_child_env(temp_dir, guard_dir),
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"verify.py child exceeded {CHILD_TIMEOUT}s and was killed") from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise HarnessError(f"could not launch/decode verify.py child: {exc!r}") from exc
        observation = _child_observation(proc, inject_mismatch=inject_mismatch, temp_dir=temp_dir)
    return ChildRun(proc.returncode, proc.stdout, proc.stderr, observation, temp_dir)


class VerifySmokeCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if Path(verify.__file__).resolve() != VERIFY_PATH:
            raise HarnessError(f"imported verify from {verify.__file__}, expected {VERIFY_PATH}")
        if Path(chapters.__file__).resolve().parent != REPO_ROOT / "chapters":
            raise HarnessError(f"imported chapters from {chapters.__file__}, expected {REPO_ROOT}")
        if ORIGINAL_CONVERTER is not chapters.numerals.chinese_to_int:
            raise HarnessError("chapters.chinese_to_int is not the chapters.numerals re-export")

    def setUp(self):
        self.addCleanup(self._assert_converter_restored)
        temp = tempfile.TemporaryDirectory(prefix="verify-test-")
        self.addCleanup(temp.cleanup)
        self.config_dir = Path(temp.name) / "config"
        env_patch = mock.patch.dict(os.environ, {"NOVEL_PIPELINE_CONFIG_DIR": str(self.config_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self._install_network_guard()

    # -- isolation helpers -------------------------------------------------

    def _install_network_guard(self):
        self.network_attempts = 0

        def blocked(*args, **kwargs):
            self.network_attempts += 1
            raise RuntimeError(NETWORK_BLOCKED)

        for owner, name in ((socket.socket, "connect"), (socket.socket, "connect_ex"),
                            (socket, "create_connection"), (socket, "getaddrinfo")):
            patcher = mock.patch.object(owner, name, blocked)
            patcher.start()
            self.addCleanup(patcher.stop)
        # LIFO: runs before the patchers are stopped.
        self.addCleanup(self._assert_no_network_attempts)

    def _assert_no_network_attempts(self):
        if self.network_attempts:
            raise HarnessError(f"{self.network_attempts} network attempt(s) during the test")

    def _assert_converter_restored(self):
        self.assertIs(chapters.chinese_to_int, ORIGINAL_CONVERTER)
        self.assertIs(chapters.chinese_to_int, chapters.numerals.chinese_to_int)

    def _probe_network_guard(self):
        probes = (
            lambda sock: sock.connect(("127.0.0.1", 9)),
            lambda sock: sock.connect_ex(("127.0.0.1", 9)),
            lambda sock: socket.create_connection(("127.0.0.1", 9), timeout=1),
            lambda sock: socket.getaddrinfo("localhost", 9),
        )
        for probe in probes:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                with self.assertRaisesRegex(RuntimeError, f"^{NETWORK_BLOCKED}$"):
                    probe(sock)
        self.assertEqual(self.network_attempts, 4)
        self.network_attempts = 0

    # -- in-process runners --------------------------------------------------

    def _run_checker(self, responses: dict, *, raise_on: str | None = None):
        ledger: list = []
        converter = _converter_double(ledger, responses, raise_on)
        stdout = io.StringIO()
        with mock.patch.object(chapters, "chinese_to_int", converter), contextlib.redirect_stdout(stdout):
            result = verify.test_chinese_numerals()
        return result, stdout.getvalue(), converter

    def _run_main(self, responses: dict, outcomes: dict | None = None, *,
                  raise_on: str | None = None) -> MainRun:
        ledger: list = []
        converter = _converter_double(ledger, responses, raise_on)
        outcomes = {**{name: True for name in OTHER_CHECKS}, **(outcomes or {})}
        checks = {name: _check_double(ledger, name, outcomes[name]) for name in OTHER_CHECKS}
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(chapters, "chinese_to_int", converter))
            for name, double in checks.items():
                stack.enter_context(mock.patch.object(verify, name, double))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            rc = verify.main()
        return MainRun(rc, stdout.getvalue(), stderr.getvalue(), ledger, converter, checks)

    # -- T1–T10 --------------------------------------------------------------

    def test_numerals_matching_cases_pass(self):
        for text, expected in CASES:
            actual = chapters.chinese_to_int(text)
            if expected is None:
                self.assertIsNone(actual, text)
            else:
                self.assertIs(type(actual), int, text)
                self.assertEqual(actual, expected, text)

        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = verify.test_chinese_numerals()
        self.assertIs(result, True, stdout.getvalue())
        self.assertEqual(_numeral_lines(stdout.getvalue()), _expected_numeral_lines(EXPECTED))

    def test_numerals_mismatch_at_each_position_fails(self):
        for text, injected in MISMATCHES:
            with self.subTest(input=text, injected=injected):
                result, stdout, converter = self._run_checker(_responses({text: injected}))
                self.assertIs(result, False,
                              f"real checker returned {result!r} although chinese_to_int({text!r}) "
                              f"returned {injected!r} (expected {EXPECTED[text]!r})\n"
                              f"converter calls={converter.call_args_list}\n--- stdout\n{stdout}")
                self.assertEqual(_numeral_lines(stdout), _expected_numeral_lines(_responses({text: injected})))
                self.assertEqual([call.args for call in converter.call_args_list], [(t,) for t in INPUTS])
                self.assertEqual(converter.call_count, 5)

    def test_main_numeral_mismatch_returns_one(self):
        run = self._run_main(_responses({"九十八": 97}))
        self.assertIs(type(run.rc), int, run.describe())
        self.assertEqual(run.rc, 1, run.describe())
        self.assertEqual(_summary_counts(run.stdout), (3, 4))
        self.assertIn(("✗", "九十八", "97", "98"), _numeral_lines(run.stdout))
        self.assertEqual(run.converter.call_count, 5)
        for name in OTHER_CHECKS:
            self.assertEqual(run.checks[name].call_count, 1, name)
        self.assertEqual(run.ledger, _expected_ledger())

    def test_main_all_checks_success_returns_zero(self):
        run = self._run_main(_responses())
        self.assertIs(type(run.rc), int, run.describe())
        self.assertEqual(run.rc, 0, run.describe())
        self.assertEqual(_summary_counts(run.stdout), (4, 4))
        self.assertEqual(_numeral_lines(run.stdout), _expected_numeral_lines(EXPECTED))
        self.assertEqual(run.ledger, _expected_ledger())
        for name in OTHER_CHECKS:
            self.assertEqual(run.checks[name].call_count, 1, name)

    def test_main_other_check_failures_continue(self):
        for name in OTHER_CHECKS:
            for kind in ("false", "exception"):
                with self.subTest(check=name, outcome=kind):
                    message = f"synthetic {name} failure"
                    outcome = False if kind == "false" else RuntimeError(message)
                    run = self._run_main(_responses(), {name: outcome})
                    self.assertIs(type(run.rc), int, run.describe())
                    self.assertEqual(run.rc, 1, run.describe())
                    self.assertEqual(_summary_counts(run.stdout), (3, 4))
                    self.assertEqual(run.ledger, _expected_ledger())
                    for other in OTHER_CHECKS:
                        self.assertEqual(run.checks[other].call_count, 1, other)
                    if kind == "exception":
                        self.assertIn("Traceback", run.stderr)
                        self.assertIn(f"RuntimeError: {message}", run.stderr)

    def test_main_converter_exception_returns_one(self):
        # The checker itself must not swallow the converter exception ...
        ledger: list = []
        converter = _converter_double(ledger, _responses(), raise_on="九十八")
        with mock.patch.object(chapters, "chinese_to_int", converter), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "^synthetic converter failure$"):
                verify.test_chinese_numerals()
        converter.assert_called_once_with("九十八")

        # ... and main() must catch it at its existing Exception boundary.
        run = self._run_main(_responses(), raise_on="九十八")
        self.assertIs(type(run.rc), int, run.describe())
        self.assertEqual(run.rc, 1, run.describe())
        self.assertEqual(_summary_counts(run.stdout), (3, 4))
        run.converter.assert_called_once_with("九十八")
        self.assertEqual(run.ledger, _expected_ledger(converted=("九十八",)))
        for name in OTHER_CHECKS:
            self.assertEqual(run.checks[name].call_count, 1, name)
        self.assertIn("synthetic converter failure", run.stdout)
        self.assertIn("Traceback", run.stderr)
        self.assertIn("RuntimeError: synthetic converter failure", run.stderr)

    def test_summary_messages_are_scoped(self):
        with self.subTest(branch="success"):
            run = self._run_main(_responses())
            self.assertIs(type(run.rc), int, run.describe())
            self.assertEqual(run.rc, 0, run.describe())
            self.assertEqual(_summary_counts(run.stdout), (4, 4))
            self.assertIn(D3_SUCCESS, run.stdout)
            self.assertIn(D3_COUNT.format(passed=4, total=4), run.stdout)
            self.assertNotIn(D3_FAILURE, run.stdout)
            self.assertNotRegex(run.stdout, _READINESS_CLAIM)
        with self.subTest(branch="failure"):
            run = self._run_main(_responses(), {"test_chunking": False})
            self.assertIs(type(run.rc), int, run.describe())
            self.assertEqual(run.rc, 1, run.describe())
            self.assertEqual(_summary_counts(run.stdout), (3, 4))
            self.assertIn(D3_FAILURE, run.stdout)
            self.assertIn(D3_COUNT.format(passed=3, total=4), run.stdout)
            self.assertNotIn(D3_SUCCESS, run.stdout)
            self.assertNotRegex(run.stdout, _READINESS_CLAIM)

    def test_process_success_runs_actual_script(self):
        child = _run_verify_child(inject_mismatch=False)
        self.assertIs(type(child.returncode), int, child.describe())
        self.assertEqual(child.returncode, 0, child.describe())
        self.assertEqual(_summary_counts(child.stdout), (4, 4))
        self.assertIn("✓ All imports successful", child.stdout)
        self.assertEqual(_numeral_lines(child.stdout), _expected_numeral_lines(EXPECTED))
        self.assertIn("✓ Detected 3 chapters", child.stdout)
        self.assertIn("Hard split test", child.stdout)
        self.assertIn("Sentence-aware test", child.stdout)
        self.assertEqual(child.observation["main_calls"], 1, child.describe())
        self.assertEqual(child.observation["main_return_type"], "int")
        self.assertEqual(child.observation["main_return_value"], 0)
        self.assertNotIn("Traceback", child.stderr)

    def test_process_mismatch_runs_main_guard_and_exits_one(self):
        child = _run_verify_child(inject_mismatch=True)
        self.assertIs(type(child.returncode), int, child.describe())
        self.assertEqual(child.returncode, 1, child.describe())
        self.assertEqual(_numeral_lines(child.stdout), _expected_numeral_lines(_responses({"九十八": SENTINEL})))
        self.assertIn("✓ All imports successful", child.stdout)
        self.assertIn("✓ Detected 3 chapters", child.stdout)
        self.assertIn("Hard split test", child.stdout)
        self.assertEqual(_summary_counts(child.stdout), (3, 4))
        self.assertEqual(child.observation["main_calls"], 1, child.describe())
        self.assertEqual(child.observation["main_return_type"], "int")
        self.assertEqual(child.observation["main_return_value"], 1)

    def test_repeated_runs_do_not_leak_fault_or_config(self):
        self._probe_network_guard()

        # In-process: inject, then the restored real converter must be clean.
        _, injected_stdout, _ = self._run_checker(_responses({"九十八": SENTINEL}))
        self.assertIn(("✗", "九十八", str(SENTINEL), "98"), _numeral_lines(injected_stdout))
        self.assertIs(chapters.chinese_to_int, ORIGINAL_CONVERTER)
        normal_stdout = io.StringIO()
        with contextlib.redirect_stdout(normal_stdout):
            normal = verify.test_chinese_numerals()
        self.assertIs(normal, True, normal_stdout.getvalue())
        self.assertNotIn(str(SENTINEL), normal_stdout.getvalue())
        self.assertEqual(_numeral_lines(normal_stdout.getvalue()), _expected_numeral_lines(EXPECTED))

        # Child processes: an injected run must not leak into the next normal run.
        injected_child = _run_verify_child(inject_mismatch=True)
        normal_child = _run_verify_child(inject_mismatch=False)
        self.assertIn(("✗", "九十八", str(SENTINEL), "98"), _numeral_lines(injected_child.stdout))
        self.assertEqual(normal_child.returncode, 0, normal_child.describe())
        self.assertNotIn(str(SENTINEL), normal_child.stdout)
        self.assertEqual(_numeral_lines(normal_child.stdout), _expected_numeral_lines(EXPECTED))
        self.assertNotEqual(injected_child.temp_dir, normal_child.temp_dir)
        for child in (injected_child, normal_child):
            self.assertIsNotNone(child.returncode)
            self.assertFalse(child.temp_dir.exists(), child.temp_dir)

        self.assertEqual(os.environ["NOVEL_PIPELINE_CONFIG_DIR"], str(self.config_dir))
        self.assertIs(chapters.chinese_to_int, ORIGINAL_CONVERTER)
        self.assertEqual(self.network_attempts, 0)


if __name__ == "__main__":
    unittest.main()
