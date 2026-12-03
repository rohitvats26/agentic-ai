# Severity and urgency thresholds (and why)

Implemented in `task2_n8n_incident_response/code/enrich.js` (node **Enrich Context**), unit-tested in `task2_n8n_incident_response/tests/code_nodes.test.js`.

## Urgency: from `minutes_since_start`
| Value | Minutes | Why |
|---|---|---|
| `new` | under 15 | A fresh report. Brief blips often clear on their own; stay calm, gather and route. |
| `ongoing` | 15 to 59 | Past the usual first-response window, so someone should be actively working on it. |
| `prolonged` | 60 or more | One hour is a common target for serious incidents. Beyond it, customers and revenue are hurt and the tone must be urgent. |

## Impact: from `users_affected`
The front desk usually gives rough, plain-language counts, so the node understands numbers (`40`, `1,200`, `2k`)
and words (`a few`=3, `several`=8, `dozens`=30, `many`/`a lot`=100, `hundreds`=300, `thousands`=3000, `everyone`=1000).
If the count is unclear it assumes **10**, a moderate number, rather than 0, because under-reporting is worse than over-reporting.

| Customers | Impact |
|---|---|
| fewer than 10 | low |
| 10 to 99 | medium |
| 100 or more | high |

## Critical function
True when the text mentions the buying path or the whole site: payment, checkout, card, charged, refund, order, cart,
login/sign-in, "site down", outage. A problem here costs money or locks customers out, so it counts for more.

## Severity hint
| Severity | Rule |
|---|---|
| **high** | 100+ customers, **or** 10+ customers **and** (critical function **or** prolonged) |
| **medium** | 10+ customers, **or** at least 1 customer with a critical function, **or** at least 1 customer and prolonged |
| **low** | everything else |

It is a *hint*: the agent may raise it with a reason but the Validate node never lets it end up below the hint.

## Tone and escalation (used by validation)
| Urgency | Expected tone | Escalation |
|---|---|---|
| new | calm | only if severity is High |
| ongoing | prompt | only if severity is High |
| prolonged | urgent, direct | Yes when severity is Medium or High |
