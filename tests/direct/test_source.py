"""Source checks that direct mode cannot enforce: the runner header GenVM actually parses."""
import json
from pathlib import Path

SOURCE = Path("contracts/task_proof.py").read_bytes()


def test_runner_header_is_exactly_parseable():
    assert SOURCE.startswith(b"# v0.4.0\n") and b"\r" not in SOURCE
    lines = SOURCE.decode().split("\n")
    leading = []
    for line in lines:
        if not line.startswith("#"):
            break
        leading.append(line[1:])
    # GenVM joins every leading comment line after the version into one JSON document
    runner = json.loads("".join(leading[1:]))
    assert runner["Depends"].startswith("py-genlayer:") and not runner["Depends"].endswith((":latest", ":test"))
    assert lines[len(leading)] == ""


def test_no_names_from_older_sdk_lines():
    text = SOURCE.decode()
    for legacy in ("from genlayer import *", "allow_storage", "gl.Contract", "run_nondet_unsafe", "u32(", "u256("):
        assert legacy not in text, legacy
