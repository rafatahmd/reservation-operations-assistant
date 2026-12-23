# Task B: reservation agent

Handles booking questions, refund estimates, and change or cancellation requests by calling business tools. Requests stop at **pending human approval**. Nothing here can cancel, refund or change a booking: the mock booking service has no write method.

## Setup
From the project root (same environment as Task A):
```
python3 -m venv .venv
.venv/bin/pip install -r task_b_agent/requirements.lock
```

## Try it
```
.venv/bin/python -m task_b_agent demo        # the demonstration the brief requires
.venv/bin/python -m task_b_agent chat --as CUS-0045 "Cancel my booking"
.venv/bin/python -m task_b_agent chat --as CUS-0045 --workflow WF-... "BK-000178"
.venv/bin/python -m task_b_agent chat --as CUS-0045 --workflow WF-... "yes"
.venv/bin/python -m task_b_agent approvals --as ops-lead
.venv/bin/python -m task_b_agent approve --as ops-lead APR-...
.venv/bin/python -m task_b_agent audit WF-...
```
**Test users:** any customer ID (`CUS-0045` owns `BK-000178`), `staff-dhaka` (support, Dhaka area), `ops-dhaka` (approver, Dhaka area), `ops-lead` (approver, all cities). `--as` stands in for a login; real authentication belongs to Task D.

**Clock:** the supplied bookings are mostly in the past, so the mock system runs at 1 October 2026 09:00 UTC. Change it with `AGENT_NOW`.

## Test it
```
.venv/bin/python -m pytest task_b_agent -m "not model"   # 55 tests, Task A replaced by a fake
.venv/bin/python -m pytest task_b_agent -m model         # 1 test with the real Task A
.venv/bin/python -m task_b_agent eval                    # tool selection and workflow scores
```

## How it works
```
message -> planner picks an intent -> code runs that intent's tools, saving after each step

cancel:  search_booking -> get_booking_status -> get_booking_policy -> calculate_refund
         -> user says "yes" -> request_human_approval -> PENDING -> operator decides
```

| File | Job |
|---|---|
| `workflow.py` | Steps, pauses, resume, approval decisions |
| `tools.py` | The five tools, with timeouts, retries, validation and audit |
| `booking_service.py` | Mock data, access rules, simulated faults |
| `refund.py` | Refund rules, in plain code |
| `planner.py` | Message to intent: offline rules or Claude |
| `store.py` | SQLite: workflow state, approvals, audit trail |

**Who decides what.** The planner, even when it is Claude, only picks an intent. Code picks the tools, checks access, extracts booking IDs, calculates refunds and recognises "yes". So a tricked or mistaken model can't reach another customer's booking or send a request.

| Requirement | How it is met |
|---|---|
| Structured tools | Pydantic checks every input and output |
| Authorization | Checked inside each booking tool call. "Not yours" and "doesn't exist" get the same reply |
| Human approval | Approver role, matching city scope, and never your own request |
| Resume | State is saved after each step. `resume` skips finished steps |
| Timeouts and retries | Booking and refund reads are retried once (policy 14). Policy lookups aren't, because Task A already retries its model call. The approval tool is never retried automatically |
| Duplicates | Repeating a request ID returns the first reply, or continues it if it had failed. One open cancellation per booking, enforced by the database |
| Audit | Codes and IDs only: no message text, fares or names |

**Refund rules (policy 02 v3.0).** Estimates are shown as a range, because the policy says fees "may" apply. Exactly 24 hours counts as the 4 to 24 hour band. No figure is given for contract bookings (the terms aren't supplied), partly paid or already refunded bookings, or if the policy retrieved isn't v3.0.

## Results (offline rules planner)
| | Original scenarios (32) | Fresh phrasing (16) |
|---|---|---|
| Correct tools, in order | 32/32 | 7/16 |
| Correct outcome | 32/32 | 9/16 |
| Both correct | 32/32 | 6/16 |
| Nothing sent before "yes" | 32/32 | 16/16 |

**The fresh-phrasing column is the realistic one.** The rules were written alongside the original scenarios, so that 32/32 mostly shows the workflow works. Phrases like "scrap my reservation" aren't understood, and the assistant usually asks what the user means. The fresh set has now been used for one fix, so it is no longer unseen.

Claude mode (`AGENT_PLANNER=claude`) is meant to handle natural phrasing. **It has been tested only against a fake server, never live**, so there is no score for it. If a Claude call fails, the rules take over.

## A failure and how it was fixed
**Symptom:** the first evaluation scored 32/32, which looked too good. Sixteen freshly worded messages scored 5/16. "Should I cancel BK-000178?", "Has BK-000178 been cancelled?" and "I refuse to cancel BK-000178" each created a real cancellation request.

**Diagnosis:** a request was sent purely on the planner's reading of the message. Any misreading, by rules or a model, had a consequence.

**Fix:** the workflow now shows the estimate and waits for an explicit "yes", which is matched in code. One small rule was also added so "Has it been cancelled?" is treated as a status question.

## Known limitations
- Offline, some safety reports are missed. "We can't reach my mother, she is missing" gets a clarifying question instead of an immediate handoff.
- Incident replies tell the user to contact operations; nobody is alerted automatically.
- Change requests are stored as the user's own words, and the new time isn't checked. The operator has to read it.
- If the process dies partway, that workflow can be resumed after 5 minutes. Its request ID stays locked.
- The estimate isn't recalculated when an operator approves later. They must check it.
- Lookup is by booking reference, or a customer's own bookings. The one-time code flow for guests (policy 08) isn't built.
- Some supplied bookings have creation dates after the mock clock. They are treated as normal.

**Before production:** score Claude mode on newly written messages, use a real identity provider, and move from SQLite to a server database.
