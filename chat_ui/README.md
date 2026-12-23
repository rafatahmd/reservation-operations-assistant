# Chat UI

A small web chat over the Task D API. You can watch each step run and the answer stream in, and see what happens inside. It is an extra: the brief doesn't ask for a UI.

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

## Behind the scenes
The panel on the right draws each request live: the sign-in check, the intent, the planned steps, each tool's result and time, how closely each policy passage matched, and the raw events. Under each step is the file that does it.

- **Slow motion** is on by default, because the work usually takes well under a tenth of a second. It only delays the drawing. The times shown are real.
- The panel shows only what the server sends in `trace` events. The plain Task D API never sends them; `python -m chat_ui` turns them on with `build_app(trace=True)`.
- `trace` events never say why access was refused, so they don't reveal whether someone else's booking exists.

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
| `trace` | The inner workings, for the panel. Demo UI only |
| `delta` | The next piece of the answer |
| `done` | The complete reply, the same as `POST /assistant/messages` returns |
| `error` | The request failed |

**The steps are live, but the answer text is not streamed straight from a model.** It is sent in small pieces, with a short delay, after the citation and number checks have passed. Streaming raw model output would show customers text that might then be rejected. The cost is a longer wait before the first word when Claude mode is on.

If the page disconnects, the work still finishes. "Try again" reuses the same idempotency key, so it can't create a second request.

## Limitations
- **Sign-in has no password.** It is for local demos, offers four test users, and exists only here, not in the Task D server. The server listens only on this computer.
- The conversation is not saved. Reloading the page clears it, but approvals are kept.
- Claude mode has never been run live, here or elsewhere in the project.
