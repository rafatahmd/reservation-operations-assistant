# Reservation Operations Assistant

AI Engineer practical assessment. Each task lives in its own folder, with its own code, tests, requirements and README, and can be run and tested alone.

| Task                      | Folder                                           | Status                                                                                                         |
| ------------------------- | ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------- |
| A: RAG policy assistant   | [task_a_rag](task_a_rag/README.md)               | Built. Claude mode not yet run live                                                                            |
| B: Agent workflow         | [task_b_agent](task_b_agent/README.md)           | Built. Claude mode not yet run live                                                                            |
| C: Anomaly detection      | [task_c_anomaly](task_c_anomaly/README.md)       | Built                                                                                                          |
| D: Backend API            | [task_d_api](task_d_api/README.md)               | Built                                                                                                          |
| E: Evaluation and testing | [task_e_evaluation](task_e_evaluation/README.md) | Built. See the [report](task_e_evaluation/REPORT.md)                                                           |
| F: Design and defense     | [docs](docs/ARCHITECTURE.md)                     | [Architecture](docs/ARCHITECTURE.md), [design questions](docs/DESIGN_QUESTIONS.md), [demo guide](docs/DEMO.md) |
| Extra: chat UI            | [chat_ui](chat_ui/README.md)                     | Built. Streams each step and the answer, and shows what happens inside                                         |

The supplied starter kit is not included in this repository. **To run anything, first copy the kit into the project root as `candidate-pack/`**, so that `candidate-pack/policies/` and `candidate-pack/data/` exist. The code only reads it.

## Quick start

```
python3 -m venv .venv
.venv/bin/pip install -r task_d_api/requirements.lock    # covers every task
.venv/bin/python -m pytest                    # every task
.venv/bin/python -m pytest task_b_agent       # one task
.venv/bin/python -m task_a_rag demo
.venv/bin/python -m task_b_agent demo
.venv/bin/python -m task_c_anomaly top
.venv/bin/python -m task_d_api examples
.venv/bin/python -m task_e_evaluation          # full report
.venv/bin/python -m chat_ui                    # chat at http://localhost:8000
```

To run the API server, copy `.env.example` to `.env` and set `API_TOKEN_SECRET` (see the Task D README). The other settings are optional.

## AI assistant disclosure

- **Tool:** Claude Code (Claude Opus 5.6)
- **What it did:** wrote most of the code, tests, evaluation questions and documentation, including the written design answers, under my direction. It also ran the tests and evaluations reported here.
