# Demo and defense guide

## Before you start
```
.venv/bin/python -m task_e_evaluation      # everything passes, and the caches are warm
```

## Demo (about 8 minutes)
| Time | Run | Point out |
|---|---|---|
| 1 min | Open [ARCHITECTURE.md](ARCHITECTURE.md) | The model picks an intent. Code does everything risky |
| 2 min | `.venv/bin/python -m task_a_rag demo` | Direct answer, two-policy answer, refusal, sources |
| 3 min | `.venv/bin/python -m task_b_agent demo` | Outage, resume, "yes", pending approval, duplicate, self-approval refused, audit trail, booking unchanged |
| Optional | `.venv/bin/python -m chat_ui`, open http://localhost:8000 | The side panel shows each part working live. Text appears only after the checks pass |
| 1 min | `.venv/bin/python -m task_c_anomaly top -n 3` | Reasons for each flag. Not fraud |
| 1 min | [API_EXAMPLES.md](../task_d_api/API_EXAMPLES.md), then [REPORT.md](../task_e_evaluation/REPORT.md) | 401, 403, 202. Show the weak scores yourself |

## Questions to expect
**Why isn't the agent more autonomous?** Cancellations have consequences. A fixed sequence can be tested and audited. The model adds language understanding, which is where it helps.

**Your scenarios score 32/32. Is it perfect?** No. I wrote them alongside the rules. On fresh phrasing it is 6 of 16. That test exposed the most serious bug.

**Does the Claude version work?** It is built and tested against a fake server, and has never run live. *(Update this if you get a key.)*

**What stops prompt injection?** It can't be fully prevented, so I limited what it can achieve. The model has no access to bookings or approvals.

**Why no refund figure for contract bookings?** Policy 09 says the contract overrides the standard rules, and the contract terms weren't supplied.

**How accurate is the anomaly detection?** It can't be measured without labels. I can show that it finds planted anomalies, and which ones it misses.

**What would you do with another day?** Run Claude live and score it, then improve retrieval for exact terms.

## Small changes you may be asked to make
Practise these, and undo each one afterwards. Tests failing after a rule change is a good sign: explain which rule they protect.

| Change | Where |
|---|---|
| Make the late cancellation fee 30% | `LATE_FEE` in `task_b_agent/refund.py`, and its text in the same file |
| Flag fewer bookings | `REVIEW` in `task_c_anomaly/detector.py` |
| Abstain more often | `RAG_MIN_SIMILARITY` in `.env` |
| Return more passages | `RAG_TOP_K` in `.env` |
| Accept "sure" as confirmation | `YES` in `task_b_agent/workflow.py` |
| Understand "scrap my booking" | `cancel` pattern in `task_b_agent/planner.py` |
| Add a policy | Add a file in the same format. The index rebuilds itself |
