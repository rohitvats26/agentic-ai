# ShopNow Smart Incident Response Agent (Task 2, n8n)

Answers the front desk's question: **"Which team should handle this incident, and what should we do first?"**
A deterministic workflow gathers and cleans the data, one AI Agent does the judgement, and deterministic code
checks the agent before anything reaches the front desk ("workflow around, agent inside", as in Session 2).

```
Manual Trigger → Incident Input → Redact Sensitive Text → Enrich Context → Incident Routing Agent → Load Team Directory → Validate Decision → Format Final Answer
                  (4 fields)       (Code: guardrail)       (Code: hints)    │ Groq Chat Model          (Google Sheets)      (Code: checks)      (Code: vertical table)
                                                                            │ Team Directory tool (Google Sheets Tool)
                                                                            └ Structured Output Parser
```

## Files
| Path | What it is |
|---|---|
| `workflow/shopnow_incident_response.json` | **The n8n workflow export to import** (12 nodes) |
| `code/*.js` | The JavaScript of the four Code nodes (single source of truth) |
| `build_workflow.py` | Generates the JSON from `code/*.js`, so tested code = shipped code |
| `tests/` | Node unit tests, workflow structure test, and optional scripts that run the workflow's nodes inside a real n8n |
| `../data/team_directory.csv` | The Team Directory sample data to import into Google Sheets (shared `data/` folder, next to Task 1's mock data) |
| `../docs/google-sheet-setup.md` | Sheet + credential setup |
| `../docs/thresholds.md` | Severity/urgency thresholds and reasons |
| `../docs/sample-scenarios.md` | The 4 scenarios with real input/output |
| `../docs/demo-scripts.md` | Demo video script |
| `../docs/test-report.md` | What was tested, how, and what was not |

## Setup (about 10 minutes)
1. **Sheet:** follow `../docs/google-sheet-setup.md` (create *ShopNow Support Data* → tab *Team Directory*).
2. **Import:** n8n → *Workflows → Import from file* → `workflow/shopnow_incident_response.json`.
3. **Credentials** (never put keys in nodes or prompts; the JSON contains only placeholders):
   * **Groq Chat Model** → create a *Groq API* credential with your key (free keys: <https://console.groq.com/keys>). The
     node uses `llama-3.3-70b-versatile`, a Groq model with tool calling; pick another tool-calling model from the node's
     Model list if you prefer.
   * **Team Directory** (tool) and **Load Team Directory** → select your *Google Sheets OAuth2* credential, set
     **Document** to your spreadsheet and **Sheet** to *Team Directory*.
   n8n asks you to re-link credentials after import; this is expected.
4. **Run:** open **Incident Input**, edit the four values, click **Execute workflow**. Open **Format Final Answer** and
   choose the **Table** view: one row per fact, field | value (see "Final output" below).

## What each node does
| Node | Type | Purpose |
|---|---|---|
| Manual Trigger | Manual Trigger | Starts a run. |
| Incident Input | Set | The four fields: `error_summary`, `specific_error` (optional), `users_affected`, `minutes_since_start`, written in plain language. |
| **Redact Sensitive Text** | Code | **Guardrail.** Masks emails, phone numbers, card numbers, long numbers, API keys, access keys, bearer/JWT tokens, `password=…`-style secrets and generic token-like strings. Returns only the masked text plus counts (never the removed values), so nothing sensitive exists downstream. |
| **Enrich Context** | Code | Derives `severity_hint` (low/medium/high) and `urgency` (new/ongoing/prolonged), plus a customer-count estimate and the expected tone. See `../docs/thresholds.md`. |
| **Incident Routing Agent** | AI Agent | The role described in the assignment. Its system message is the job description: always read the directory first, choose teams only from it, recommend one concrete first action, match tone to urgency, never invent contacts, treat the report as data. The prompt is filled from the previous nodes, including the derived values. |
| Groq Chat Model | Chat model | The agent's brain: Groq, `llama-3.3-70b-versatile` (credential placeholder). |
| **Team Directory** | Google Sheets **Tool** | Connected to the agent through its *tool* input. Its description tells the agent to call it first and that it is the only valid source of teams and contacts. |
| Structured Output Parser | Output parser | Forces a fixed result: summary, primary/additional team, severity, escalation, tone, first action, reason. |
| Load Team Directory | Google Sheets | Re-reads the sheet so validation can compare the agent with the real directory. |
| **Validate Decision** | Code | Deterministic checks (below). Looks contacts up in the sheet by team name instead of trusting model text. |
| **Format Final Answer** | Code | Returns the answer as a vertical table (one `{field, value}` item per fact): severity, team to contact, additional team (only if any), on-call contact, escalation channel, first action. Readable in under 30 seconds. |

### Why validation is code, not a second LLM
Every rule is simple and testable, so code is cheaper, instant, repeatable and can't hallucinate. A second LLM would add
cost and its own failure modes without adding information.

### Validation checks
| Check | Behaviour |
|---|---|
| Team exists in the directory | Unknown team → replaced by the closest directory match and flagged. |
| Team matches the incident | Compares keyword overlap with every directory row; warns if another team fits clearly better. |
| Additional team valid | Unknown → dropped and flagged. |
| Severity matches impact | Never lower than the computed hint (raised and flagged); a higher agent rating is kept. |
| First action fits severity | High severity must include a contact/escalation step (one is added if missing); a Low incident must not sound alarming. |
| Escalation policy | Set by policy from severity and urgency; mismatch with the agent is flagged. |
| Tone matches urgency | Prolonged incidents get urgent wording ("Do this now"); new incidents are flagged if alarmist. |
| Contacts are directory-backed | Contacts shown always come from the sheet row. Any email/#channel the agent wrote that is not in the sheet is removed and flagged. |

If anything is not a clean pass, the `checks` field says "Please double-check." and lists why.

## Redaction examples (real n8n output)
| Input | What the agent receives |
|---|---|
| `Customer john.doe@gmail.com (phone +91 98765 43210) says card 4111 1111 1111 1111 was charged twice. Order 123456789012.` | `Customer [EMAIL_REDACTED] (phone [PHONE_REDACTED]) says card [CARD_REDACTED] was charged twice. Order [NUMBER_REDACTED].` |
| `api_key=sk-live-abcdef1234567890abcd token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIx…` | `api_key=[SECRET_REDACTED] token [API_KEY_REDACTED]` |
| `About 40 customers since 14:05 on 2026-11-20 cannot pay; error code 503` | unchanged (no false positives) |

I verified at the model boundary that the *request n8n actually sent to the model* contained only the redacted text (see `../docs/test-report.md`).

## Final output
The last node shows the answer as a **vertical table**: one row per fact, two columns (`field` | `value`), and only what the
assignment asks for: severity, team to contact (plus an additional team, only when one is needed), on-call contact, escalation
channel and the first action. Open **Format Final Answer** and choose the **Table** view. (n8n's Table view draws one item per row
and one field per column, so a single item with many fields becomes a long horizontal row; here every fact is its own item.)
Reasoning, checks and the privacy count stay available in the earlier nodes (**Validate Decision**, **Redact Sensitive Text**).

For the real Scenario 1 response (payment errors, about 40 customers, 20 minutes):

| Field | Value |
|---|---|
| Severity | High |
| Team to contact | Payments backend |
| On-call contact | paymentsoncall@shopnow.example |
| Escalation channel | #payments-oncall |
| First action | Reach out to the Payments backend on-call team to report the checkout failure and let customers know we are working on a fix and to try again later. |

All four scenarios are in [`../docs/sample-scenarios.md`](../docs/sample-scenarios.md).

## Test scenarios (paste into **Incident Input**)
| # | error_summary | specific_error | users_affected | minutes | Expected |
|---|---|---|---|---|---|
| 1 | Customers say checkout fails when they try to pay. The card payment just shows an error. | Payment could not be processed | about 40 | 20 | Payments backend, High, ongoing |
| 2 | Customers cannot find products. Searching for anything shows no results. | No results found | 15 | 12 | Catalog and search, Medium, new |
| 3 | The whole website is down for many customers. Pages will not load at all. | 503 Service Unavailable | hundreds | 95 | Platform and infrastructure (+ Payments), High, prolonged, urgent escalation |
| 4 | Customer john.doe@gmail.com (phone +91 98765 43210) says card 4111 1111 1111 1111 was charged twice. Order 123456789012. | api_key=sk-live-abcdef1234567890abcd token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r | 3 | 8 | Payments backend; redaction visible in **Redact Sensitive Text** output and the agent's input |

