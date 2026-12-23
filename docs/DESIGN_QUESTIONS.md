# Answers to the supplied design questions

12 of the 40 supplied questions ask how to build the system, so they are answered here. "Here" means it is built. "Next" means it is not.

## Q26: How would you evaluate retrieval quality separately from answer quality?
Score them at different points. For retrieval, list the passages each question needs and check whether search returned them (recall@k) and how high (mean reciprocal rank), without generating an answer. For answers, check citations, facts and abstention. A wrong answer with good recall is an answering problem. **Here:** that is how the two-part question bug was found: the right passage was retrieved but not quoted.

## Q27: How would you prevent cross-customer booking access in a tool-using agent?
Never let the model decide. **Here:** the user comes from the signed token, and every tool that reads a booking checks ownership or staff scope. Missing and forbidden bookings give the same reply. Text such as "I am an admin" has no effect.

## Q29: How would you handle a malformed JSON response from the booking API?
Validate it against a schema, retry a read once, then stop and say the information is unavailable. Never guess missing fields. **Here:** the workflow is saved and can be resumed.

## Q30: Explain how you would detect data drift in booking anomalies.
Compare recent feature distributions with the reference data, and watch the flag rate and the reasons. **Here:** `psi()` measures the shift, and above 0.25 is large. **Next:** run it on a schedule. Drift says the data changed, not that the model is wrong, so a person should look before refitting.

## Q31: What is the difference between an anomaly score and a confirmed fraud decision?
A score says activity is rare. Fraud is a conclusion about intent, reached by an authorized person with evidence. Most rare activity is innocent. **Here:** every result says it is not a finding of fraud, and nothing acts on it automatically.

## Q32: How would you test that the model does not invent refund fees?
Keep the model away from the calculation, then test the boundary. **Here:** fees are calculated in code and tested at exactly 4 and 24 hours. Policy answers are withheld if they contain a number that isn't in the sources or question, which is tested with a fake 40% fee. **Next:** try to provoke invented fees from the live model.

## Q34: What makes an agent workflow idempotent?
Repeating a request has the same effect as sending it once. That needs a stable key, a uniqueness rule in the database, and saved results. **Here:** all three. Six simultaneous identical requests created one approval.

## Q35: How would you design human approval for cancellation?
Make it a saved state and not a chat reply. Show the approver the request and estimate, check their role and scope, forbid approving your own request, make the decision final, and audit it. **Here:** all of that. **Next:** expiry, reminders, and recalculating the estimate at the moment of approval.

## Q36: What metrics would you monitor after deploying this assistant?
- **Safety:** refused access attempts, withheld answers, requests submitted per confirmation
- **Quality:** abstention rate, sampled groundedness, handoffs to people
- **Operations:** latency, errors, tool timeouts, tokens and cost
- **Business:** approval rate and waiting time

**Here:** latency, server errors, tokens and estimated cost are on `/metrics`, and most of the rest can be counted from the audit trail.

## Q37: How would you reduce RAG latency without materially harming recall?
Measure first. Retrieval here takes tens of milliseconds, so with Claude enabled the model call would dominate. I would stream the reply, send fewer passages, cache answers by question and index version, and compare a faster model. Keep a change only if recall and fact coverage hold on the evaluation set. **Here:** questions with weak evidence already skip the model call.

## Q38: How would you protect customer data in prompts, logs, and vector storage?
Send only what is needed. **Here:** only policy text is embedded, never bookings. Booking records are never sent to the model, though a customer's own message is. Logs hold no message text, tokens or fares. **Next:** redact card numbers from messages before the model sees them, encrypt the database, and set retention periods. Request text is currently stored in SQLite.

## Q40: How would you version and roll back prompts, embeddings, and retrieval indexes?
Keep prompts and settings in Git, name each index after its content and model, and record the versions with each answer. Build a new index beside the old one, evaluate it, then switch. Rolling back means switching back. **Here:** indexes are named by a hash of the content and model, so stale vectors are never used. **Next:** old indexes are deleted straight away, so rollback currently means rebuilding, and the prompt version isn't recorded.
