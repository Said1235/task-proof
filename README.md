# Task Proof

Task Proof is a GenLayer Intelligent Contract that settles one question: **does a delivered document meet the terms both sides agreed to before the work began?**

The client fixes the acceptance criteria, the worker delivers a public HTTPS link, and GenLayer validators judge that document criterion by criterion. The contract moves no funds.

## Flow

| Step | Who | Call | Job status afterwards |
|---|---|---|---|
| 1. Publish the task with 2–5 criteria | client | `create_job` | `OPEN` |
| 2. Take the task | worker (not the client) | `accept_job` | `IN_PROGRESS` |
| 3. Hand in a link | worker | `submit_delivery` | `IN_PROGRESS` |
| 4. Request the verdict | client or worker | `evaluate_delivery` | `VERIFIED`, `NEEDS_REVISION` or `INCONCLUSIVE` |

Only the criteria and the document are shown to the model, so write criteria that stand on their own: the title and description are part of the agreement but are not judged.

Each job allows two deliveries. `VERIFIED` is final. A delivery that was never evaluated is marked `SUPERSEDED` when a new one replaces it, and still counts toward the two.

## Verdicts

Every criterion gets its own status, and the contract derives the overall result from them:

| Criterion statuses | Overall result |
|---|---|
| all `MET` | `VERIFIED` |
| any `UNVERIFIABLE` | `INCONCLUSIVE` |
| otherwise, any `NOT_MET` | `NEEDS_REVISION` |

A `MET` must carry a literal quote from the document (at least 8 characters, or the whole document if shorter). Without one it is downgraded to `UNVERIFIABLE`. The GenLayer node normalizes prompts before the model reads them (it deletes tabs and invisible characters and applies Unicode NFKC), so a quote may match the document either as published or in that normalized form.

## What validators check

Each validator fetches the link and runs its own evaluation. It accepts the leader's result only if:

- the job, receipt, delivery number and agreement hash match contract storage;
- its own SHA-256 and byte size of the document are identical;
- every criterion is present, in order, with the same status and reason code;
- every quote appears in its own copy of the document.

The quoted text itself is chosen by the leader: validators check that it is in the document, not that it is the best or even a relevant passage. Treat quotes as an illustration and the statuses as the verdict.

If validators do not agree, nothing is stored and the delivery stays `PENDING`.

## Interface

| Method | Type | Returns |
|---|---|---|
| `create_job(title, description, criteria)` | write | job id (`job-1`, …) |
| `accept_job(job_id)` | write | — |
| `submit_delivery(job_id, url)` | write | receipt id (`rcpt-1`, …) |
| `evaluate_delivery(receipt_id)` | write | — |
| `get_job(job_id)` | view | job, or `found: false` |
| `get_receipt(receipt_id)` | view | receipt, or `found: false` |
| `get_receipt_id(job_id, delivery_index)` | view | receipt id, or empty string |
| `get_job_receipts(job_id)` | view | the job's receipts |

A receipt holds a verdict only when its `status` is `EVALUATED`.

Errors start with `[EXPECTED]` (invalid call), `[EXTERNAL]` (bad source), `[TRANSIENT]` (source temporarily down) or `[LLM_ERROR]` (unusable model answer).

## Input limits

| Input | Limit |
|---|---|
| Title / description / criterion | 120 / 1000 / 300 characters |
| Link | `https`, public domain name, default port, up to 500 characters |
| Document | UTF-8 text, up to 100,000 bytes |

Title, description and criteria may not contain invisible characters (zero-width space, direction overrides, Unicode tags). Zero-width joiners stay allowed.

## Development

Requires Python 3.12.

```bash
pip install -r requirements.txt
export GENVM_VERSION=v0.6.0-rc14

genvm-lint check contracts/task_proof.py
pytest tests/direct
python tools/mutation_validator.py   # M03 is expected to survive: it cannot change behavior
python tools/mutation_state.py
python tools/mutation_audit.py
```

Integration tests run against a GenLayer network and pay transaction fees:

```bash
gltest tests/integration -v -s --network studionet
```

## Deploy

Requires GenLayer CLI 0.40.5 or later, which estimates and attaches the transaction fee. The constructor takes no arguments.

```bash
genlayer network set studionet
genlayer deploy --contract contracts/task_proof.py
genlayer schema <address>
```

## Limitations

- Not yet exercised with live validators and real models.
- `VERIFIED` means the document at the link met the criteria when it was evaluated. It does not show who wrote it, and the same link can be delivered to other jobs.
- Only the document's hash and size are stored. Whoever controls the link can change it before or after the evaluation, so prefer immutable links such as a file at a specific commit.
- There is no cancel, timeout or reassignment. A job stays `IN_PROGRESS` if the worker never delivers or both links fail, and any wallet other than the client can take an open job.
- One client can use a second wallet as worker, so verified jobs are not a measure of reputation.
- A document can try to instruct the model, and every validator reads the same document. Delimiters and code checks reduce this risk; they do not remove it.
- Quoted excerpts (up to 200 characters per criterion) are public on chain and come from the delivered document: display them as plain text.
- A domain name that resolves to a private address must be blocked by the node, not the contract.
