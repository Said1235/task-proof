"""TaskProof - KNOWN LIMITS found by the audit.

These tests assert what the contract does TODAY. They are not a statement that the
behaviour is desirable: changing it needs a new method, a new argument or a new business
rule. If one of them fails, the limit was changed and the README must be updated.
"""

from tests.direct.support import (
    BODY,
    URL,
    all_met,
    capture_leader,
    in_progress,
    item,
    mock_world,
    new_job,
    validator_accepts,
)


def test_limit_validator_does_not_judge_quote_relevance(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract, job_id, receipt_id = in_progress(direct_vm, direct_deploy, direct_alice, direct_bob)
    mock_world(direct_vm)
    proposal = capture_leader(direct_vm, contract, direct_alice, receipt_id)
    proposal["results"][1]["evidence_excerpt"] = "License: MIT"  # unrelated to "coverage above 90%"
    assert validator_accepts(direct_vm, proposal)


def test_limit_two_dead_urls_leave_the_job_stuck(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract, job_id, first = in_progress(direct_vm, direct_deploy, direct_alice, direct_bob)
    direct_vm.sender = direct_bob
    second = contract.submit_delivery(job_id, URL)
    mock_world(direct_vm, status=404)
    with direct_vm.expect_revert("[EXTERNAL]"):
        contract.evaluate_delivery(second)
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("delivery limit reached"):
        contract.submit_delivery(job_id, URL)
    assert contract.get_job(job_id)["status"] == "IN_PROGRESS"


def test_limit_any_other_wallet_can_take_an_open_job(direct_vm, direct_deploy, direct_alice, direct_charlie):
    contract, job_id = new_job(direct_vm, direct_deploy, direct_alice)
    direct_vm.sender = direct_charlie
    contract.accept_job(job_id)
    assert contract.get_job(job_id)["status"] == "IN_PROGRESS"


def test_limit_the_same_url_verifies_for_different_workers(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_charlie
):
    contract, first_job, first = in_progress(direct_vm, direct_deploy, direct_alice, direct_bob)
    direct_vm.sender = direct_alice
    second_job = contract.create_job("Other", "Other", ["criterion one", "criterion two"])
    direct_vm.sender = direct_charlie
    contract.accept_job(second_job)
    second = contract.submit_delivery(second_job, URL)
    mock_world(direct_vm, llm=[item("C1", "MET", "License: MIT"), item("C2", "MET", "License: MIT")])
    direct_vm.sender = direct_alice
    contract.evaluate_delivery(second)
    mock_world(direct_vm)
    contract.evaluate_delivery(first)
    assert contract.get_job(first_job)["status"] == "VERIFIED"
    assert contract.get_job(second_job)["status"] == "VERIFIED"


def test_limit_title_and_description_are_not_shown_to_the_model(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract, job_id = new_job(
        direct_vm, direct_deploy, direct_alice, title="ZZTITLE", description="ZZDESCRIPTION"
    )
    direct_vm.sender = direct_bob
    contract.accept_job(job_id)
    receipt_id = contract.submit_delivery(job_id, URL)
    mock_world(direct_vm)
    direct_vm.clear_mocks()
    direct_vm.mock_web(r"example\.com", {"status": 200, "body": BODY.encode()})
    direct_vm.mock_llm(r"(?s).*ZZ(TITLE|DESCRIPTION).*", "not json")
    from tests.direct.support import llm_payload

    direct_vm.mock_llm(r".*", llm_payload(*all_met()))
    contract.evaluate_delivery(receipt_id)  # would fail if the prompt carried either field
    assert contract.get_receipt(receipt_id)["status"] == "EVALUATED"


def test_hostile_oversized_body_is_rejected_and_stores_nothing(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract, job_id, receipt_id = in_progress(direct_vm, direct_deploy, direct_alice, direct_bob)
    mock_world(direct_vm, body=("<div a='" + "x" * 50 + "'><!--<<<>>>-->" ) * 5000)  # ~370 KB
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("content exceeds size limit"):
        contract.evaluate_delivery(receipt_id)
    assert contract.get_receipt(receipt_id)["status"] == "PENDING"


def test_largest_hostile_body_is_processed_quickly(direct_vm, direct_deploy, direct_alice, direct_bob):
    import time

    hostile = ("<<<" * 33000)[:99000] + "\n" + BODY
    contract, job_id, receipt_id = in_progress(direct_vm, direct_deploy, direct_alice, direct_bob)
    mock_world(direct_vm, body=hostile)
    direct_vm.sender = direct_alice
    started = time.monotonic()
    contract.evaluate_delivery(receipt_id)
    assert time.monotonic() - started < 5
