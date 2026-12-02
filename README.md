# n8n invoice intake demo

A small n8n workflow that receives an invoice as text, extracts its fields, checks them, and answers
`accepted` or `needs_review` with the reasons. It runs on n8n 2.35.7 and is covered by end-to-end tests.

```mermaid
flowchart LR
  W[Webhook POST /invoice-intake] --> N[Normalize input]
  N --> Q{Use LLM?}
  Q -- yes --> L[LLM extract<br/>HTTP Request] --> K[Keep LLM answer]
  Q -- no --> E[Extract fields]
  K --> E
  E --> V[Validate]
  V --> A{Accepted?}
  A -- yes --> R1[Respond 200 accepted]
  A -- no --> R2[Respond 202 needs_review]
```

## What it shows

- **A webhook-driven workflow** with branching, Code nodes, an HTTP Request node and two webhook responses.
- **An LLM step that is never trusted on its own.** The model only extracts. Deterministic checks decide.
- **A fallback.** If the LLM call fails or answers with something that is not JSON, the flow uses the regex
  parser and reports `extraction_method: "regex_fallback"` together with the error.
- **Checks that send doubtful invoices to a person:** required fields, the Romanian CUI control digit,
  `net + VAT = total`, VAT against the stated rate, and an issue date that is not in the future.

## Try it

You need Docker and nothing else. There is no manual import and no n8n account to create first.

```bash
docker compose up -d --wait
```

A one-shot `n8n-init` container prepares the database, imports the workflow and publishes it. n8n then
starts on http://localhost:5678, and the command returns when the container reports healthy.

Send an invoice from bash:

```bash
curl -s -X POST http://localhost:5678/webhook/invoice-intake \
  -H 'Content-Type: application/json' \
  -d "$(jq -Rs '{text: .}' samples/valid.txt)"
```

or from PowerShell:

```powershell
$text = [IO.File]::ReadAllText((Resolve-Path samples/valid.txt))
$body = [Text.Encoding]::UTF8.GetBytes((@{ text = $text } | ConvertTo-Json))
Invoke-RestMethod -Method Post -Uri http://localhost:5678/webhook/invoice-intake -ContentType 'application/json; charset=utf-8' -Body $body
```

Answer for `samples/valid.txt`:

```json
{
  "status": "accepted",
  "reasons": [],
  "extraction_method": "regex",
  "llm_error": null,
  "invoice": {
    "supplier_name": "EXEMPLU DISTRIBUTIE SRL",
    "supplier_cui": "RO12345674",
    "invoice_number": "Seria EXM nr. 000123",
    "issue_date": "2026-11-28",
    "currency": "RON",
    "net": 1000,
    "vat_rate": 21,
    "vat": 210,
    "total": 1210
  }
}
```

`samples/bad_total.txt`, `samples/bad_cui.txt` and `samples/missing_date.txt` each return HTTP 202 with
`status: "needs_review"` and the reason, for example `["invalid_cui_checksum"]`.

If the very first request answers `404 ... is not registered`, n8n is still activating the workflow. Send
it again.

To look at the workflow, open http://localhost:5678. n8n asks for a local owner account on the first visit;
the workflow is already there, published. A second `docker compose up` does not import it again, so changes
made in the editor stay. `docker compose down` stops everything; with `-v` it also deletes the n8n volume.

### Why an init step

n8n answers `/healthz` with 200 as soon as its port is open. Database migrations start after that, and on a
new volume they take a while. If `n8n import:workflow` runs through `docker compose exec` during that time,
a second process starts migrating the same SQLite file and stops with `SQLITE_ERROR: duplicate column name`.
The first Docker run of this demo on a second machine failed exactly this way.

So nothing here runs the CLI next to a starting server. `n8n-init` finishes before n8n starts, and the
container health check uses `/healthz/readiness`, which waits for the migrations. One gap is left: readiness
turns 200 slightly before n8n activates published workflows. That is why the tests wait for the webhook
itself and not for a health endpoint.

### Using a real model

Add `"use_llm": true` to the request body. In the **Normalize input** node, set `llm_base_url` and `llm_model`
for your provider (any OpenAI-compatible chat endpoint). In the **LLM extract** node, choose your credential
under *Authentication*. The default URL points at the local mock used by the tests.

## Tests

```bash
bash scripts/ci.sh
```

The script imports the workflow into a throwaway n8n, publishes it, starts n8n and a mock LLM, and runs
13 end-to-end tests against the real webhook:

| Area | What is checked |
| --- | --- |
| Regex path | a valid invoice is accepted; wrong total, wrong CUI, missing date, empty text, VAT that does not match the rate and a future date all go to review; Windows line endings and a byte-order mark do not change the answer |
| CUI control digit | 12 generated numbers and 12 corrupted ones, compared with an independent Python implementation |
| LLM path | the model's answer is used; it still goes through the checks; an HTTP error and a non-JSON answer both fall back to regex |

The LLM branch is tested against `tests/mock_llm.py`, not against a paid provider.

CI runs a second job for the Docker path: `docker compose up -d --wait` on a new volume, the nine tests that
need no mock LLM against the container, the two commands from "Try it" as written, and a second `up` to
check that nothing is imported twice.

## Limits

- The regex parser understands one plain-text layout (see `samples/`). Other layouts need the LLM branch.
- Nothing is stored. The workflow answers the caller; a sink (sheet, database) is the next step.
- `needs_review` is returned to the caller. A Telegram approval step for a person is the next step.
- CI runs the PowerShell command with PowerShell 7 on Linux. Windows PowerShell 5.1 is not covered by CI.

## How this was built

With an AI coding assistant (Claude). The workflow logic is exercised by `scripts/ci.sh`; the Docker path
and the commands in "Try it" by the second CI job.
