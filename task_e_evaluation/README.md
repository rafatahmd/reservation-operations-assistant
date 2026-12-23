# Task E: evaluation and testing

One command runs every test suite and evaluation, asks the assistant the supplied questions, and writes [REPORT.md](REPORT.md) and `results.json`:
```
.venv/bin/pip install -r task_e_evaluation/requirements.lock
.venv/bin/python -m task_e_evaluation
```
It runs offline and always uses the same modes, whatever `.env` says. Test this task alone with `.venv/bin/python -m pytest task_e_evaluation`.

- `expectations.py`: what a correct result looks like for each of the 40 supplied questions
- `report.py`: runs everything and writes the report

The kit has no expected answers, so ours were written from the policy documents. A test confirms each expected fact really appears in the policy it names. Questions that fail are listed, and the system wasn't tuned to them afterwards.
