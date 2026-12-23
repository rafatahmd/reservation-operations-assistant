# Architecture and design notes

## Diagram
```mermaid
flowchart TD
    U[Customer or staff] -->|token + request| API[Task D: HTTP API]
    API -->|user and role| WF[Task B: workflow]
    WF -->|message| PL[Planner: rules or Claude]
    PL -->|intent only| WF
    WF --> TB[Tool runner: validate, authorize, time out, audit]
    TB --> BK[(Mock bookings, read-only)]
    TB --> RF[Refund rules in code]
    TB --> RAG[Task A: policy RAG]
    RAG --> VS[(Chroma vectors)]
    RAG --> GEN[Answer: quotes or Claude]
    TB --> AP[(SQLite: state, approvals, audit)]
    H[Human approver] -->|decision| API
    API --> AN[Task C: anomaly scores, staff only]
```

## Data flow: cancelling a booking
1. The API checks the token and looks up the user's role on the server.
2. The planner reads the message and returns an intent, "cancel". It returns nothing else.
3. Code extracts the booking ID and runs the tools in a fixed order: search, status, policy, refund estimate. Access is checked in every tool that reads a booking. State is saved after each step.
4. The user sees the estimate and must reply "yes".
5. An approval request is stored as pending, and the workflow pauses.
6. An approver with the right city scope decides. The decision is recorded, and **the booking is never changed**: no code exists that could do it.

If a step fails, the workflow stops. Resuming continues from that step.

## Main risks and controls
| Risk | Control |
|---|---|
| Prompt injection in a message or document | The model can only pick an intent or word an answer. Access, refunds and approvals are code |
| Reading someone else's booking | Checked in every booking tool call. "Not yours" and "doesn't exist" look the same |
| An invented policy or fee | Answers must cite retrieved passages, and numbers must appear in them. Refunds are calculated in code |
| A misread request | Nothing is sent without an explicit "yes", then a human decides |
| Duplicate requests | Idempotency keys, and one open cancellation per booking enforced by the database |
| Private data in logs | Logs hold codes, user IDs and route patterns, with no message text or fares. A few error reasons are logged by type only |
| Approving your own request | Refused |

## Trade-offs
| Choice | Why | Cost |
|---|---|---|
| Fixed workflow, not a free-running agent | Predictable, testable and easy to audit | New kinds of request need code |
| Offline mode by default | Runs without a key, and tests are repeatable | Weak on natural phrasing: 6 of 16 fresh messages fully right |
| Chroma and SQLite, not PostgreSQL | No server to set up | Not suited to several servers |
| Vector search only | Adding keyword search lowered recall from 0.922 to 0.889 overall | Can miss exact terms, such as "card number" |
| Rarity scores, not machine learning | No labels, and every flag has a reason | Finds only the kinds of oddity we chose to look for |
| "Yes" step before sending | A misreading can't submit anything | One extra message |

## Failures found and fixed
| Failure | How it was found | Fix |
|---|---|---|
| Questions like "Should I cancel?" created real requests | A perfect 32/32 looked suspicious, so new phrasings were tried | Require "yes", checked in code |
| Two-part questions lost half the answer | A failing test, then the saved retrieval ranks | Search each part separately |
| Repeat customers were flagged unfairly | The flag rate rose for newer bookings | Compare only customers with enough history |
| One outage could cause four model attempts | Reading the code before adding the API | Retry in one place only |

The first is the best one to present. Details are in the [Task B README](../task_b_agent/README.md).

## Limitations
- **Claude mode has never been run live.** It has only been tested against a fake server.
- Offline, 6 of the 26 supplied questions asked through the assistant aren't fully answered. See the [report](../task_e_evaluation/REPORT.md).
- Offline mode sometimes answers questions the policies don't cover, by quoting unrelated rules.
- Contract terms weren't supplied, so contract bookings get no refund figure.
- The mock clock is fixed at 1 October 2026, because the supplied bookings are historical.
- The one-time code flow for guests (policy 08) isn't built. Guests are refused.
- The brief mentions luggage and additional-stop policies, but the pack has none.

## Before production
1. Run Claude mode on newly written questions, and set a minimum score for release.
2. Replace the test tokens with a real identity provider, and add rate limits and HTTPS.
3. Move to PostgreSQL with pgvector, and run slow model calls in a queue.
4. Connect real contract terms, and have Finance sign off the refund rules.
5. Alert a person automatically when someone reports an incident.
6. Record reviewer decisions on anomaly flags, to get real labels.
