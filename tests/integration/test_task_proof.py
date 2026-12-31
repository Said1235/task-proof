"""Task Proof integration tests: leader + validators consensus with mocked web and model answers.

    gltest tests/integration -v -s --network studionet

Studio charges fees on every deploy and write; each one is estimated just before it is sent.
The opt-in live test uses real validators and a real page:

    TASKPROOF_LIVE_URL=https://... gltest tests/integration -k live -s
"""

import hashlib
import json
import os

import pytest
from gltest import create_accounts, get_contract_factory, get_gl_client, get_validator_factory
from gltest.assertions import tx_execution_succeeded

URL = "https://example.com/deliverable.md"
BODY = (
    "TaskProof sample deliverable\n\n"
    "The service exposes a GET /users endpoint returning JSON.\n"
    "Test coverage reached 95% across the whole suite.\n"
    "License: MIT\n"
)
CRITERIA = [
    "The deliverable documents a GET /users endpoint",
    "Test coverage is above 90%",
    "The deliverable declares the MIT license",
]
QUOTES = {
    "C1": "exposes a GET /users endpoint",
    "C2": "Test coverage reached 95%",
    "C3": "License: MIT",
}
VALIDATORS = 5
WAIT = {"wait_interval": 10000, "wait_retries": 30}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _llm(*items):
    return json.dumps({"results": list(items)})


def _met(cid):
    return {"criterion_id": cid, "status": "MET", "evidence_excerpt": QUOTES[cid]}


def _unmet(cid):
    return {"criterion_id": cid, "status": "NOT_MET", "evidence_excerpt": ""}


def _context(body=BODY, llm=None, status=200):
    """Validators that all see the same web evidence and answer the model prompt alike."""
    llm = llm if llm is not None else _llm(_met("C1"), _met("C2"), _met("C3"))
    validators = get_validator_factory().batch_create_mock_validators(
        count=VALIDATORS,
        mock_llm_response={"nondet_exec_prompt": {"DELIVERABLE_BEGIN": llm}},
        mock_web_response={
            "nondet_web_request": {
                URL: {"method": "GET", "status": status, "body": body},
            }
        },
    )
    return {"validators": [v.to_dict() for v in validators]}


def _fees(estimate):
    return {k: estimate[k] for k in ("distribution", "messageAllocations", "feeValue") if k in estimate}


def _tx(contract, account, method, args, context=None, **wait):
    """State-changing call signed by ``account``; returns the transaction receipt."""
    client = get_gl_client()
    if method == "evaluate_delivery":  # calls the model: size the deposit by simulating this write
        estimate = client.estimate_transaction_fees_for_write(
            address=contract.address, function_name=method, account=account, args=args, sim_config=context
        )
    else:
        estimate = client.estimate_transaction_fees()
    bound = contract.connect(account)
    return getattr(bound, method)(args=args).transact(
        fees=_fees(estimate), transaction_context=context, **(wait or WAIT)
    )


def _read(contract, method, args):
    return getattr(contract, method)(args=args).call()


@pytest.fixture
def parties():
    accounts = create_accounts(n_accounts=3)
    return {"client": accounts[0], "worker": accounts[1], "stranger": accounts[2]}


@pytest.fixture
def taskproof():
    """A freshly deployed TaskProof."""
    fees = _fees(get_gl_client().estimate_transaction_fees())
    return get_contract_factory("TaskProof").deploy(args=[], fees=fees)


def _ready_job(taskproof, parties):
    """create_job -> accept_job -> submit_delivery; returns (job_id, receipt_id)."""
    assert tx_execution_succeeded(
        _tx(taskproof, parties["client"], "create_job", ["API task", "Build an API", CRITERIA])
    )
    job_id = "job-1"
    assert tx_execution_succeeded(_tx(taskproof, parties["worker"], "accept_job", [job_id]))
    assert tx_execution_succeeded(
        _tx(taskproof, parties["worker"], "submit_delivery", [job_id, URL])
    )
    receipt_id = _read(taskproof, "get_receipt_id", [job_id, 1])
    assert receipt_id == "rcpt-1"
    return job_id, receipt_id


def _evaluate(taskproof, account, receipt_id, context=None):
    return _tx(taskproof, account, "evaluate_delivery", [receipt_id], context or _context())


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #


@pytest.mark.integration
def test_full_flow_reaches_consensus_and_stores_a_verifiable_receipt(taskproof, parties):
    job_id, receipt_id = _ready_job(taskproof, parties)

    job = _read(taskproof, "get_job", [job_id])
    assert job["status"] == "IN_PROGRESS"
    assert job["worker"].lower() == parties["worker"].address.lower()
    assert len(job["agreement_hash"]) == 64

    assert tx_execution_succeeded(_evaluate(taskproof, parties["client"], receipt_id))

    receipt = _read(taskproof, "get_receipt", [receipt_id])
    assert receipt["status"] == "EVALUATED"
    assert receipt["overall_status"] == "VERIFIED"
    # Hash and size are computed by the contract from the exact bytes it fetched.
    assert receipt["evidence_hash"] == hashlib.sha256(BODY.encode()).hexdigest()
    assert receipt["evidence_size"] == len(BODY.encode())
    assert [r["criterion_id"] for r in receipt["results"]] == ["C1", "C2", "C3"]
    assert all(
        r["status"] == "MET" and r["reason_code"] == "MEETS_CRITERION" for r in receipt["results"]
    )
    normalized = " ".join(BODY.split())
    assert all(r["evidence_excerpt"] in normalized for r in receipt["results"])
    # The receipt is bound to the committed agreement.
    assert receipt["agreement_hash"] == job["agreement_hash"]
    assert receipt["job_id"] == job_id and receipt["delivery_index"] == 1
    assert _read(taskproof, "get_job", [job_id])["status"] == "VERIFIED"
    assert _read(taskproof, "get_receipt_id", [job_id, 1]) == receipt_id


@pytest.mark.integration
def test_unmet_criterion_needs_revision_and_corrective_delivery(taskproof, parties):
    job_id, first = _ready_job(taskproof, parties)
    unmet = _context(llm=_llm(_unmet("C1"), _met("C2"), _met("C3")))
    assert tx_execution_succeeded(_evaluate(taskproof, parties["client"], first, unmet))

    receipt = _read(taskproof, "get_receipt", [first])
    assert receipt["overall_status"] == "NEEDS_REVISION"
    assert [r["status"] for r in receipt["results"]] == ["NOT_MET", "MET", "MET"]
    assert _read(taskproof, "get_job", [job_id])["status"] == "NEEDS_REVISION"

    assert tx_execution_succeeded(
        _tx(taskproof, parties["worker"], "submit_delivery", [job_id, URL])
    )
    second = _read(taskproof, "get_receipt_id", [job_id, 2])
    assert second == "rcpt-2" and second != first
    assert tx_execution_succeeded(_evaluate(taskproof, parties["client"], second))
    assert _read(taskproof, "get_receipt", [second])["overall_status"] == "VERIFIED"
    # The first receipt keeps its own history.
    assert _read(taskproof, "get_receipt", [first])["overall_status"] == "NEEDS_REVISION"
    listed = _read(taskproof, "get_job_receipts", [job_id])
    assert [r["receipt_id"] for r in listed] == [first, second]


@pytest.mark.integration
def test_fabricated_approval_cannot_become_verified(taskproof, parties):
    """Every validator's own model 'approves' with an invented quote => never VERIFIED."""
    job_id, receipt_id = _ready_job(taskproof, parties)
    invented = _llm(
        *[
            {"criterion_id": c, "status": "MET", "evidence_excerpt": "Everything is perfect"}
            for c in ("C1", "C2", "C3")
        ]
    )
    result = _evaluate(taskproof, parties["client"], receipt_id, _context(llm=invented))
    assert tx_execution_succeeded(result)
    receipt = _read(taskproof, "get_receipt", [receipt_id])
    assert receipt["overall_status"] == "INCONCLUSIVE"
    assert all(r["status"] == "UNVERIFIABLE" for r in receipt["results"])
    assert _read(taskproof, "get_job", [job_id])["status"] == "INCONCLUSIVE"


@pytest.mark.integration
def test_unreachable_source_leaves_no_receipt_result(taskproof, parties):
    """HTTP 404 is an execution error, not a business decision: nothing is stored."""
    job_id, receipt_id = _ready_job(taskproof, parties)
    result = _evaluate(taskproof, parties["client"], receipt_id, _context(status=404))
    assert not tx_execution_succeeded(result)
    receipt = _read(taskproof, "get_receipt", [receipt_id])
    assert receipt["status"] == "PENDING"
    assert receipt["results"] == [] and receipt["overall_status"] == ""
    assert _read(taskproof, "get_job", [job_id])["status"] == "IN_PROGRESS"


@pytest.mark.integration
def test_access_control_and_replay_are_enforced_on_chain(taskproof, parties):
    job_id, receipt_id = _ready_job(taskproof, parties)

    assert not tx_execution_succeeded(_evaluate(taskproof, parties["stranger"], receipt_id))
    assert _read(taskproof, "get_receipt", [receipt_id])["status"] == "PENDING"

    # The client cannot deliver on the worker's behalf.
    assert not tx_execution_succeeded(
        _tx(taskproof, parties["client"], "submit_delivery", [job_id, URL])
    )

    assert tx_execution_succeeded(_evaluate(taskproof, parties["worker"], receipt_id))
    stored = _read(taskproof, "get_receipt", [receipt_id])
    assert stored["evaluation_requested_by"].lower() == parties["worker"].address.lower()

    # A second evaluation (even with hostile evidence) cannot overwrite the stored result.
    hostile = _context(llm=_llm(_unmet("C1"), _unmet("C2"), _unmet("C3")))
    assert not tx_execution_succeeded(
        _evaluate(taskproof, parties["client"], receipt_id, hostile)
    )
    assert _read(taskproof, "get_receipt", [receipt_id]) == stored


@pytest.mark.integration
def test_two_jobs_same_worker_same_url_keep_receipts_apart(taskproof, parties):
    for title in ("Job A", "Job B"):
        assert tx_execution_succeeded(
            _tx(taskproof, parties["client"], "create_job", [title, "Task", CRITERIA])
        )
    for job_id in ("job-1", "job-2"):
        assert tx_execution_succeeded(_tx(taskproof, parties["worker"], "accept_job", [job_id]))
    for job_id in ("job-1", "job-2"):
        assert tx_execution_succeeded(
            _tx(taskproof, parties["worker"], "submit_delivery", [job_id, URL])
        )

    rcpt_a = _read(taskproof, "get_receipt_id", ["job-1", 1])
    rcpt_b = _read(taskproof, "get_receipt_id", ["job-2", 1])
    assert rcpt_a != rcpt_b
    assert _read(taskproof, "get_receipt", [rcpt_a])["job_id"] == "job-1"
    assert _read(taskproof, "get_receipt", [rcpt_b])["job_id"] == "job-2"

    assert tx_execution_succeeded(_evaluate(taskproof, parties["client"], rcpt_b))
    assert _read(taskproof, "get_job", ["job-2"])["status"] == "VERIFIED"
    assert _read(taskproof, "get_job", ["job-1"])["status"] == "IN_PROGRESS"
    assert _read(taskproof, "get_receipt", [rcpt_a])["status"] == "PENDING"


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("TASKPROOF_LIVE_URL"),
    reason="set TASKPROOF_LIVE_URL (public https page) to run against real LLM validators",
)
def test_live_validators_reach_consensus_on_a_real_page(taskproof, parties):
    """Opt-in: real web fetch + real LLM validators (no mocks)."""
    live_url = os.environ["TASKPROOF_LIVE_URL"]
    criteria = json.loads(os.environ.get("TASKPROOF_LIVE_CRITERIA", "null")) or [
        "The page contains a title",
        "The page contains at least one paragraph of text",
    ]
    assert tx_execution_succeeded(
        _tx(taskproof, parties["client"], "create_job", ["Live", "Live check", criteria])
    )
    assert tx_execution_succeeded(_tx(taskproof, parties["worker"], "accept_job", ["job-1"]))
    assert tx_execution_succeeded(
        _tx(taskproof, parties["worker"], "submit_delivery", ["job-1", live_url])
    )
    result = _tx(
        taskproof, parties["client"], "evaluate_delivery", ["rcpt-1"],
        wait_interval=15000, wait_retries=60,
    )
    assert tx_execution_succeeded(result)
    receipt = _read(taskproof, "get_receipt", ["rcpt-1"])
    assert receipt["status"] == "EVALUATED" and len(receipt["evidence_hash"]) == 64
    ids = [r["criterion_id"] for r in receipt["results"]]
    assert ids == [f"C{i + 1}" for i in range(len(criteria))]
