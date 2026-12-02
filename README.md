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

```bash
docker compose up -d            # n8n on http://localhost:5678
```

In n8n: **Workflows → Import from file →** `workflow/invoice-intake.json`, then **Publish**.

```bash
curl -s -X POST http://localhost:5678/webhook/invoice-intake \
  -H 'Content-Type: application/json' \
  -d "$(jq -Rs '{text: .}' samples/valid.txt)"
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

## Limits

- The regex parser understands one plain-text layout (see `samples/`). Other layouts need the LLM branch.
- Nothing is stored. The workflow answers the caller; a sink (sheet, database) is the next step.
- `needs_review` is returned to the caller. A Telegram approval step for a person is the next step.

## How this was built

With an AI coding assistant (Claude). Everything stated above is exercised by `scripts/ci.sh`.
