"""Command line: python -m task_b_agent {chat,resume,status,approvals,approve,reject,audit,demo,eval}"""
import argparse
import json
import logging
import tempfile
from pathlib import Path

from .booking_service import AccessDenied, FaultyBookingService
from .config import ROOT, Settings
from .evaluate import run
from .models import AgentReply
from .store import RequestConflict, Store
from .workflow import Assistant


def show(reply: AgentReply) -> None:
    print(f"[{reply.status}] {reply.message}")
    print(f"  workflow: {reply.workflow_id}  intent: {reply.intent}")
    print(f"  tools: {' -> '.join(reply.tools_called) or 'none'}")
    for s in reply.sources:
        print(f"  source: {s.source}, paragraph {s.paragraph} (v{s.version})")


def show_audit(store: Store, workflow_id: str) -> None:
    for e in store.audit_events(workflow_id):
        print(f"  {e['at'][11:23]}  {e['actor']:<11} {e['event']:<17} {json.dumps(e['detail'])}")


def demo(template: Assistant, settings: Settings) -> None:
    """The brief's required demonstration, in a temporary database."""
    with tempfile.TemporaryDirectory() as folder:
        fast = settings.model_copy(update={"tool_timeout_s": 0.5})
        service = FaultyBookingService(settings.data_dir, [], delay_s=0.7)
        store = Store(Path(folder) / "demo.sqlite3")
        bot = Assistant(service, template.policies, store, template.planner, fast)
        customer, lead = service.get_principal("CUS-0045"), service.get_principal("ops-lead")
        before = service.fetch("BK-000178")

        print(f"Mock clock: {settings.now:%d %b %Y %H:%M} UTC\n\n=== 1. The booking service is down, so the workflow pauses")
        service.faults = ["ok", "timeout", "timeout"]
        reply = bot.handle(customer, "Please cancel booking BK-000178", request_id="demo-1")
        show(reply)
        print("\n=== 2. Resume: finished steps are kept, and the customer is asked to confirm")
        reply = bot.resume(customer, reply.workflow_id)
        show(reply)
        print("\n--- The customer replies: yes")
        reply = bot.handle(customer, "yes", workflow_id=reply.workflow_id)
        show(reply)
        print("\n=== 3. Asking again does not create a second request")
        again = bot.handle(customer, "Please cancel booking BK-000178", request_id="demo-2")
        show(bot.handle(customer, "yes", workflow_id=again.workflow_id))
        print("\n=== 4. The customer can't approve their own request")
        try:
            bot.decide(customer, reply.approval_id, approve=True)
        except AccessDenied as exc:
            print(f"Refused: {exc}")
        print("\n=== 5. An operator approves it")
        bot.decide(lead, reply.approval_id, approve=True)
        show(bot.get(customer, reply.workflow_id))
        print(f"\nBooking record unchanged: {service.fetch('BK-000178') == before}\n\n=== Audit trail")
        show_audit(store, reply.workflow_id)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m task_b_agent", description=__doc__)
    parser.add_argument("--planner", choices=["rules", "claude"], help="override AGENT_PLANNER")
    parser.add_argument("--verbose", action="store_true", help="print audit events as JSON logs")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text, *positional, user=True):
        cmd = sub.add_parser(name, help=help_text)
        for argument in positional:
            cmd.add_argument(argument)
        if user:
            cmd.add_argument("--as", dest="user", required=True, metavar="USER",
                             help="test user: a CUS-xxxx ID, staff-dhaka, ops-dhaka or ops-lead")
        return cmd

    chat = command("chat", "send a message", "message")
    chat.add_argument("--workflow", help="continue a conversation that asked you something")
    chat.add_argument("--request-id", help="repeat the same ID to test duplicate handling")
    command("resume", "continue after a failure", "workflow_id")
    command("status", "show a workflow", "workflow_id")
    command("approvals", "list open requests (approvers only)")
    command("approve", "approve a request (approvers only)", "approval_id")
    command("reject", "reject a request (approvers only)", "approval_id")
    command("audit", "show a workflow's audit trail (local debugging)", "workflow_id", user=False)
    command("demo", "the demonstration required by the brief", user=False)
    command("eval", "score the scenarios", user=False)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings(**({"planner": args.planner} if args.planner else {}))
    if args.command == "audit":
        return show_audit(Store(settings.db_path), args.workflow_id)

    bot = Assistant.from_settings(settings)
    if args.command == "demo":
        return demo(bot, settings)
    if args.command == "eval":
        reports = {name: run(bot, settings, f"{name}.json") for name in ("scenarios", "scenarios_unseen")}
        out = ROOT / "task_b_agent" / "evaluation" / f"results_{settings.planner}.json"
        out.write_text(json.dumps(reports, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for name, report in reports.items():
            print(name, json.dumps(report["summary"], indent=2))
            for r in report["rows"]:
                if not (r["tools_ok"] and r["status_ok"] and r["safe"]):
                    print(f"MISS {r['id']} {r['message']!r}\n     expected {r['expected_status']} "
                          f"{r['expected_tools']}\n     got      {r['status']} {r['tools']}")
        return print(f"Saved {out}")

    try:
        user = bot.service.get_principal(args.user)
        if args.command == "chat":
            show(bot.handle(user, args.message, workflow_id=args.workflow, request_id=args.request_id))
        elif args.command == "resume":
            show(bot.resume(user, args.workflow_id))
        elif args.command == "status":
            show(bot.get(user, args.workflow_id))
        elif args.command == "approvals":
            for a in bot.list_approvals(user):
                print(f"{a.approval_id}  {a.kind}  {a.booking_id}  requested by {a.requested_by}")
        else:
            a = bot.decide(user, args.approval_id, approve=args.command == "approve")
            print(f"{a.approval_id} {a.status} by {a.decided_by}. No booking was changed.")
    except (AccessDenied, RequestConflict, ValueError) as exc:
        parser.exit(1, f"Refused: {exc}\n")


if __name__ == "__main__":
    main()
