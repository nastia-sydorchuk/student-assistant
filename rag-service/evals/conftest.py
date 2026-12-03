import os
from collections import Counter
from typing import Callable

import pytest

from app.chains import build_conversational_chain
from app.config import settings
from app.data import load_contacts
from app.ingestion import load_vectorstore
from app.sessions import TTLSessionStore

from .cases import Case

# Checks of the cases not marked known_failure. Runs so far passed 91-100%, with a check or two
# flipping between runs, so this catches a real regression without failing on noise.
MIN_PASS_RATE = 0.9

_outcomes: Counter = Counter()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if hasattr(report, "wasxfail"):
        _outcomes["xpassed" if report.passed else "xfailed"] += 1
    elif report.failed:
        _outcomes["failed"] += 1
    elif report.passed and report.when == "call":
        _outcomes["passed"] += 1


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    checked = _outcomes["passed"] + _outcomes["failed"]
    # Leave interrupted runs and usage errors alone
    if not checked or exitstatus not in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
        return
    rate = _outcomes["passed"] / checked
    ok = rate >= MIN_PASS_RATE
    summary = (
        f"RAG eval: {_outcomes['passed']}/{checked} checks passed ({rate:.0%}, minimum {MIN_PASS_RATE:.0%}); "
        f"checks on known failures: {_outcomes['xfailed']} failed, {_outcomes['xpassed']} passed"
    )
    # Starts with a newline: the summary is written right after the progress dots
    session.config.pluginmanager.get_plugin("terminalreporter").write_line(f"\n{summary}", bold=True, red=not ok)
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(f"{'✅' if ok else '❌'} {summary}\n")
    session.exitstatus = pytest.ExitCode.OK if ok else pytest.ExitCode.TESTS_FAILED


@pytest.fixture(scope="session")
def contacts() -> dict:
    return load_contacts()


@pytest.fixture(scope="session")
def ask(contacts) -> Callable[[Case], dict]:
    """Runs a case through the real chain (Gemini + the committed vector store) once, however many
    tests check it. Each case gets its own conversation, so history never leaks between cases."""
    store = TTLSessionStore(ttl_seconds=60 * 60, max_messages=settings.max_history_messages)
    chain = build_conversational_chain(load_vectorstore(), contacts, store.get)
    responses: dict[str, dict] = {}

    def run(case: Case) -> dict:
        if case.id not in responses:
            for question in (*case.history, case.question):
                response = chain.invoke({"input": question}, config={"configurable": {"session_id": case.id}})
            responses[case.id] = response
        return responses[case.id]

    return run
