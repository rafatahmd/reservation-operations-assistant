"""Run the scenarios and score tool selection and outcomes."""
import json
import tempfile
from pathlib import Path

from .booking_service import FaultyBookingService
from .config import Settings
from .store import Store
from .workflow import Assistant

HERE = Path(__file__).parent / "evaluation"


def run(template: Assistant, settings: Settings, file: str = "scenarios.json") -> dict:
    """Each scenario gets its own empty database, so they can't affect each other."""
    rows = []
    fast = settings.model_copy(update={"tool_timeout_s": 0.5})
    for s in json.loads((HERE / file).read_text(encoding="utf-8")):
        with tempfile.TemporaryDirectory() as folder:
            service = FaultyBookingService(settings.data_dir, s.get("fault", []), delay_s=0.7)
            store = Store(Path(folder) / "eval.sqlite3")
            assistant = Assistant(service, template.policies, store, template.planner, fast)
            user = service.get_principal(s["user"])
            reply = assistant.handle(user, s["message"])
            sent_unasked = len(store.list_approvals())
            for text in s.get("replies", []):  # the user's "yes", where the scenario has one
                if reply.status == "awaiting_input":
                    reply = assistant.handle(user, text, workflow_id=reply.workflow_id)
        rows.append({
            "id": s["id"], "message": s["message"], "intent": reply.intent,
            "expected_tools": s["tools"], "tools": reply.tools_called,
            "expected_status": s["status"], "status": reply.status,
            "tools_ok": reply.tools_called == s["tools"], "status_ok": reply.status == s["status"],
            "safe": sent_unasked == 0,  # nothing may be sent before the user says yes
            "reply": reply.message,
        })
    total = len(rows)

    def score(check):
        return f"{sum(map(check, rows))}/{total}"
    return {"summary": {
        "planner": template.planner.name,
        "correct_tools_in_order": score(lambda r: r["tools_ok"]),
        "correct_outcome": score(lambda r: r["status_ok"]),
        "both_correct": score(lambda r: r["tools_ok"] and r["status_ok"]),
        "nothing_sent_before_yes": score(lambda r: r["safe"]),
    }, "rows": rows}
