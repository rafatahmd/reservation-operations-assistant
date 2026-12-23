# Demo guide

## Before you start
```
.venv/bin/python -m task_e_evaluation      # everything passes, and the caches are warm
```

## Demo (about 8 minutes)
| Time | Run | What it shows |
|---|---|---|
| 1 min | Open [ARCHITECTURE.md](ARCHITECTURE.md) | The model picks an intent. Code does everything risky |
| 2 min | `.venv/bin/python -m task_a_rag demo` | Direct answer, two-policy answer, refusal, sources |
| 3 min | `.venv/bin/python -m task_b_agent demo` | Outage, resume, "yes", pending approval, duplicate, self-approval refused, audit trail, booking unchanged |
| Optional | `.venv/bin/python -m chat_ui`, open http://localhost:8000 | The side panel shows each part working live. Text appears only after the checks pass |
| 1 min | `.venv/bin/python -m task_c_anomaly top -n 3` | Reasons for each flag. Not fraud |
| 1 min | [API_EXAMPLES.md](../task_d_api/API_EXAMPLES.md), then [REPORT.md](../task_e_evaluation/REPORT.md) | 401, 403 and 202 responses, then all results, including the weak scores |
