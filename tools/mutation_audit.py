"""Mutation round for the audit fixes: undo each correction and require a test to fail.

Run from the repository root (mutants live in a temporary directory; the real contract is never
modified):
    python tools/mutation_audit.py
"""
import os
import subprocess
import tempfile

SRC = "contracts/task_proof.py"
MUTANT = os.path.join(tempfile.mkdtemp(prefix="taskproof_mut_"), "task_proof.py")
orig = open(SRC, encoding="utf-8").read()


def sub(old, new):
    assert orig.count(old) == 1, (orig.count(old), old[:70])
    return orig.replace(old, new)


M = {
    "A01 closing marker without token": sub('end = "<<<DELIVERABLE_END " + token + ">>>"', 'end = "<<<DELIVERABLE_END>>>"'),
    "A02 content rewritten in the prompt again": sub('        + content\n', '        + content.replace("<<<", "< < <").replace(">>>", "> > >")\n'),
    "A03 code fences stripped from the reply": sub('    text = raw.strip()\n', '    text = raw.strip().replace("```", "")\n'),
    "A04 malformed URL not handled": sub('    except ValueError:\n        _fail(ERR_EXPECTED, "url is invalid")', '    except ZeroDivisionError:\n        _fail(ERR_EXPECTED, "url is invalid")'),
    "A05 invisible characters allowed": sub('        if _is_hidden(code):\n', '        if False:\n'),
    "A06 node view unused": sub('    node_view = _node_view(content)\n', '    node_view = ""\n'),
    "A07 node view keeps tabs": sub('[0x09, 0x0B, 0x0C, 0x00AD,', '[0x0B, 0x0C, 0x00AD,'),
    "A08 node view without NFKC": sub('unicodedata.normalize("NFKC", content).translate', 'content.translate'),
    "A09 validator ignores the node view": sub('item["status"], item["evidence_excerpt"], my_content_norm, my_node_view', 'item["status"], item["evidence_excerpt"], my_content_norm'),
    "A10 no length floor in either view": sub('(len(excerpt) >= MIN_EXCERPT_LEN or excerpt == document)', 'True'),
}
survivors = []
for name, src in M.items():
    open(MUTANT, "w", encoding="utf-8").write(src)
    run = subprocess.run(
        ["pytest", "tests/direct", "--ignore=tests/direct/test_source.py", "-q", "-x", "-p", "no:cacheprovider"],
        capture_output=True, text=True, env={**os.environ, "TASKPROOF_CONTRACT": MUTANT},
    )
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAILED")][:1]
    killed = run.returncode != 0
    print(("KILLED  " if killed else "SURVIVED"), name, "->", (failed[0].split("::", 1)[1][:80] if failed else ""))
    if not killed:
        survivors.append(name)
print("\nsurvivors:", survivors)
