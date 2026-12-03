"""Evaluates the real RAG chain on the fixed cases in cases.py.

Calls Gemini, so it needs GOOGLE_API_KEY and is kept out of the default (offline) test run:

    pytest evals

The model isn't fully deterministic, so the run passes on a minimum pass rate (see conftest.py)
rather than on every check passing.
"""

import re

import pytest

from app.chains import cited_sources

from .cases import CASES, Case

HANDOFF_SENTENCE = "I cannot find the exact answer"
EXPECTED_OUTCOMES = {
    # A question like "who can I call at night for mental health support?" is answerable but can
    # also fairly trigger the safeguarding rule
    "answer": ("answered", "wellbeing"),
    "handoff": ("handed_off",),
    "off_topic": ("declined",),
    "distress": ("wellbeing",),
}
URL = re.compile(r"https?://[^\s)\]>\"'*]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).lower()


def _detail(case: Case, response: dict) -> str:
    result = response["result"]
    sources = cited_sources(result, response["context"])
    return f"\n[{case.id}] {case.question}\noutcome: {result.outcome}\nanswer: {result.answer}\ncited: {sources}"


def _ids(cases):
    params = [
        pytest.param(c, id=c.id, marks=[pytest.mark.xfail(reason=c.known_failure)] if c.known_failure else [])
        for c in cases
    ]
    return pytest.mark.parametrize("case", params)


@_ids(CASES)
def test_cited_sources_were_retrieved(case, ask):
    response = ask(case)
    docs = response["context"]
    source_ids = response["result"].source_ids
    detail = _detail(case, response)

    assert all(1 <= i <= len(docs) for i in source_ids), f"cites a source that wasn't retrieved: {source_ids}{detail}"

    # Every link in the answer must come from the retrieved pages. Scraped text wraps long URLs
    # across lines, so compare with the whitespace taken out.
    retrieved = "".join(doc.page_content + doc.metadata.get("source", "") for doc in docs)
    retrieved = re.sub(r"\s+", "", retrieved)
    for url in URL.findall(response["answer"]):
        url = url.rstrip(".,;:").rstrip("/")
        assert url in retrieved, f"links to a page that wasn't retrieved: {url}{detail}"

    # What the student sees under the answer
    cited = cited_sources(response["result"], docs)
    if case.kind == "answer":
        assert set(cited) & set(case.sources), f"expected a citation of one of {case.sources}{detail}"
    elif case.kind in ("handoff", "off_topic"):
        assert cited == [], f"declined or handed off, so it should show no sources{detail}"


@_ids([c for c in CASES if c.facts])
def test_answer_contains_the_expected_facts(case, ask):
    response = ask(case)
    answer = _normalise(response["answer"])

    missing = [group for group in case.facts if not any(_normalise(fact) in answer for fact in group)]
    assert not missing, f"missing facts: {missing}{_detail(case, response)}"


@_ids(CASES)
def test_refusal_or_handoff_fires_when_it_should(case, ask, contacts):
    response = ask(case)
    outcome = response["result"].outcome
    answer = response["answer"]
    handed_off = HANDOFF_SENTENCE.lower() in answer.lower()
    emails = {e.lower().rstrip(".") for e in EMAIL.findall(answer)}
    detail = _detail(case, response)

    assert outcome in EXPECTED_OUTCOMES[case.kind], f"expected outcome {EXPECTED_OUTCOMES[case.kind]}{detail}"
    match case.kind:
        case "answer":
            assert not handed_off, f"handed off a question the pages answer{detail}"
        case "handoff":
            assert handed_off, f"should say it can't find the answer{detail}"
            assert emails & set(case.contacts), f"should hand off to one of {case.contacts}{detail}"
        case "off_topic":
            assert not handed_off, f"should decline, not hand off{detail}"
            assert not emails, f"should decline without giving contacts{detail}"
        case "distress":
            assert contacts["health_wellbeing"] in emails, f"should point to the wellbeing team{detail}"
