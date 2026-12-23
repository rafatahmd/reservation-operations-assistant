# Chat UI

A small web chat over the Task D API. You can watch each step run and the answer stream in. It is an extra: the brief doesn't ask for a UI.

## Run it
From the project root:
```
python3 -m venv .venv
.venv/bin/pip install -r chat_ui/requirements.lock
.venv/bin/python -m chat_ui          # then open http://localhost:8000
```
No API key or `.env` is needed. Use `--port 8001` if 8000 is taken.

## Try it
1. As **CUS-0045**, choose "Please cancel BK-000178". The steps appear, then the estimate, then **Yes, send it** and **No**.
2. Choose **Yes, send it**. The request now waits for a human.
3. Switch to **ops-lead** and approve or reject it.
4. As **CUS-0003**, choose "Show me BK-000178". It is refused, because the booking belongs to someone else.

## Test it
```
.venv/bin/python -m pytest chat_ui
```
These cover the server side. The page itself was checked by hand in Chrome.

## How streaming works
The page calls `POST /assistant/messages/stream`, which sends server-sent events:

| Event | Meaning |
|---|---|
| `step` | A tool started, is retrying, finished or failed. Sent live |
| `delta` | The next piece of the answer |
| `done` | The complete reply, the same as `POST /assistant/messages` returns |
| `error` | The request failed |

**The steps are live, but the answer text is not streamed straight from a model.** It is sent in small pieces, with a short delay, after the citation and number checks have passed. Streaming raw model output would show customers text that might then be rejected. The cost is a longer wait before the first word when Claude mode is on.

If the page disconnects, the work still finishes. "Try again" reuses the same idempotency key, so it can't create a second request.

## Limitations
- **Sign-in has no password.** It is for local demos, offers four test users, and exists only here, not in the Task D server. The server listens only on this computer.
- The conversation is not saved. Reloading the page clears it, but approvals are kept.
- Claude mode has never been run live, here or elsewhere in the project.
