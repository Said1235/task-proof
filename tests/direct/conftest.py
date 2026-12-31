import pytest


@pytest.fixture(autouse=True)
def faithful_llm_mock(monkeypatch):
    """genlayer-test parses JSON-looking mock strings into dicts, but the v0.4 SDK expects the
    node's answer as TEXT. Deliver the mocked string unparsed, as a real node does."""
    import gltest.direct.wasi_mock as wm

    original = wm._handle_llm_request

    def faithful(vm, data):
        response = vm._match_llm_mock(data.get("prompt", ""))
        if response is not None:
            return {"ok": response}
        return original(vm, data)

    monkeypatch.setattr(wm, "_handle_llm_request", faithful)


@pytest.fixture(autouse=True)
def require_picklable_blocks(direct_vm):
    """leader_fn / validator_fn must serialize, as they have to on a real node."""
    direct_vm.check_pickling = True
