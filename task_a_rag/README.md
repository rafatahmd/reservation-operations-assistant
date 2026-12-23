# Task A: RAG policy assistant

Answers questions from the 15 policy files in `candidate-pack/policies`, cites its sources, and says so when the policies don't cover something. It runs on its own: no API key, database server or other task is needed.

## Setup
Run everything from the project root (Python 3.12):
```
python3 -m venv .venv
.venv/bin/pip install -r task_a_rag/requirements.lock
```
The first run downloads a local embedding model (about 70 MB).

## Try it
```
.venv/bin/python -m task_a_rag demo                      # the 3 questions the brief requires
.venv/bin/python -m task_a_rag ask "Can a VIP customer skip identity verification?"
.venv/bin/python -m task_a_rag ask "..." --json          # full structured response
.venv/bin/python -m task_a_rag search "refund time"      # retrieval only, with scores
```

## Test it
```
.venv/bin/python -m pytest task_a_rag -m "not model"     # 27 fast tests
.venv/bin/python -m pytest task_a_rag -m model           # 3 tests with the real embedding model
.venv/bin/python -m task_a_rag eval                      # scores, saved in evaluation/
```

## How it works
```
policy files -> one chunk per paragraph -> local embeddings -> Chroma
                                                                 |
question -> split into parts -> search -> similarity cutoff -> version conflict check
                                              |                       |
                                          "not covered"       "needs a human"
         -> generate answer -> check citations and numbers -> answer with sources
```

| File | Job |
|---|---|
| `ingestion.py` | Load files, read version and date, split into chunks |
| `store.py` | Embeddings and vector search |
| `generators.py` | Write the answer: offline or Claude |
| `pipeline.py` | Connects the steps and applies the safety checks |
| `evaluate.py` | Scoring |

**Answer modes**
- `extractive` (default): quotes the best-matching policy text. No LLM, so it can't invent a rule, but it can quote an irrelevant one.
- `claude`: writes a direct answer from the same passages. Set `RAG_GENERATOR=claude` and `ANTHROPIC_API_KEY` in `.env`. It uses Claude Opus 5.6, with automatic fallback to another Claude model if a safety filter declines the request. **It has been tested only against a fake server, never live.**

**Design choices**
- **One chunk per paragraph.** Each paragraph in this pack is one rule, so citations point at exactly one rule. The title is added for the embedding because short paragraphs lose their context.
- **Index named by content hash.** Editing a policy or changing the model forces a rebuild, so stale vectors are never used.
- **Checks in code, not only in the prompt.** An answer is withheld if it cites a passage that wasn't retrieved, or contains a number that is in neither its sources nor the question.
- **Policy text is sent to Claude as data**, separate from the instructions, to limit prompt injection.
- **Failures are reported** as `unavailable`, with at most one retry (policy 14).

## Results (offline mode)
43 questions with hand-written expected passages. "Dev" was used for tuning.

| | Dev (14) | Test (19) | Holdout (10) |
|---|---|---|---|
| Recall@5: share of the needed passages retrieved | 0.963 | 0.893 | 0.929 |
| Mean reciprocal rank: how high the first one ranks | 0.787 | 0.729 | 0.893 |
| Citation precision: share of quotes that were needed | 0.611 | 0.369 | 0.524 |
| Fact coverage: expected facts found in the quotes | 0.833 | 0.786 | 0.786 |
| Answered when it should | 9/9 | 14/14 | 7/7 |
| Declined when it should | 5/5 | 4/5 | 2/3 |
| Grounded | 1.0 | 1.0 | 1.0 |

**How to read this**
- "Answered when it should" only means it gave an answer. Fact coverage shows whether the answer was useful.
- Grounded means every citation was retrieved and every number appears in the sources or question. A score of 1.0 is expected here, because this mode only quotes. It becomes a real test in Claude mode.
- The test and holdout results were both seen before the final design was chosen, so none of these figures is a fully unseen score. The sets are small: one question can move a score by several points.

## A failure and how it was fixed
**Symptom:** "If I cancel 30 hours before pickup, how much do I get back and how long until the money arrives?" was answered without the refund timing.

**Diagnosis:** the saved results showed the refund passage *was* retrieved, in 3rd place. The offline answerer dropped it, because it only quoted passages scoring close to the best one.

**Fix:** split multi-part questions, search each part, and always quote the best match for each. Test fact coverage rose from 0.714 to 0.786, and no other question got worse.

**Tried and rejected:** BM25 keyword ranking merged with vector search. Dev fact coverage rose to 1.0, but across all 30 answerable questions recall fell from 0.922 to 0.889, and "Can the assistant cancel a booking automatically?" began quoting irrelevant rules. Fact coverage was slightly better overall (0.85 against 0.80), which didn't justify the trade.

## Known limitations
- **Near-miss questions can fool the cutoff.** "What is the fee for adding an extra stop?" and "Can I pay in instalments?" aren't covered, but resemble covered topics, so offline mode quotes unrelated rules. Claude is instructed to decline these; that is unproven until run live.
- Offline mode quotes rules and doesn't reason. It won't say "no, 3 hours is too late".
- Automatic conflict detection only catches two versions of the same policy. Other contradictions depend on Claude noticing them.
- The number check reads digits, not words such as "twenty".
- Multi-part questions are split only where "and" is followed by a question word.
- The pack has no luggage or additional-stop policy, although the brief mentions them as examples.

**Before production:** run Claude mode against the evaluation set, have someone else write a larger question set, and test a reranker.
