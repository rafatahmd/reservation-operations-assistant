"use strict";
// All text goes in through textContent, never innerHTML, so a message can't inject markup.

const $ = (id) => document.getElementById(id);
const STEP_NAMES = {
  search_booking: "Finding the booking",
  get_booking_status: "Checking its status",
  get_booking_policy: "Reading the policies",
  calculate_refund: "Estimating the refund",
  request_human_approval: "Sending to a human operator",
};
const STATUS_NAMES = {
  pending_approval: "Waiting for a human operator",
  awaiting_input: "Needs your reply",
  failed: "Temporarily unavailable",
  denied: "No access",
  handoff: "Needs a person",
};
const SUGGESTIONS = {
  "CUS-0045": ["Please cancel BK-000178", "How much would I get back if I cancel BK-000178?",
    "Can a VIP customer skip identity verification?", "Can I bring my dog in the car?"],
  "CUS-0003": ["Cancel my booking", "What is the payment status for BK-000685?",
    "How long does an approved refund usually take?", "Show me BK-000178"],
  "staff-dhaka": ["Show BK-000178", "What is the refund estimate for BK-000003?",
    "Who can set a no-show status?"],
  "ops-lead": ["Show BK-000178", "What should be logged for an approved booking change?"],
};

let token = null;
let workflowId = null; // set while the assistant is waiting for a reply
let busy = false;
let session = 0; // goes up when the user changes, so late replies are dropped

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(label, onClick, className) {
  const node = el("button", className, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function scrollDown() {
  const main = document.querySelector("main");
  main.scrollTop = main.scrollHeight;
}

async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) throw await readError(response);
  return response;
}

async function readError(response) {
  const data = await response.json().catch(() => null);
  if (response.status === 401) return new Error("Your session has ended. Choose the user again to sign in.");
  return new Error(data?.error?.message ?? "The server could not answer.");
}

// Reads server-sent events from a POST response (EventSource can't send a token).
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      const [name, data] = block.split("\n");
      yield [name.slice("event: ".length), JSON.parse(data.slice("data: ".length))];
    }
  }
}

function setBusy(value) {
  busy = value;
  $("send").disabled = value;
}

function renderText(box, text) {
  const lines = text.replace(/ ?\[[\w-]+#p[\d.]+\]/g, "").split("\n").filter(Boolean);
  box.replaceChildren(...lines.map((line) =>
    line.startsWith("- ") ? el("p", "quote", line.slice(2)) : el("p", "", line)));
}

function clearActions() {
  document.querySelectorAll(".actions").forEach((node) => node.remove());
}

async function send(text, retryOf) {
  if (busy || !token) return;
  const mySession = session;
  const body = retryOf ?? {
    message: text,
    idempotency_key: crypto.randomUUID(), // the same key on a retry continues the same request
    ...(workflowId && { workflow_id: workflowId }),
  };
  setBusy(true);
  clearActions();
  $("empty").hidden = true;
  if (!retryOf) $("log").append(el("li", "mine", text));

  const item = el("li", "reply");
  const steps = el("ul", "steps");
  const answer = el("div");
  item.append(steps, answer);
  $("log").append(item);
  scrollDown();

  inside.start();
  const rows = {};
  let written = "";
  let finished = false;
  try {
    const response = await api("POST", "/assistant/messages/stream", body);
    for await (const [name, data] of readEvents(response)) {
      if (mySession !== session) return;
      inside.show(name, data);
      if (name === "step") {
        if (!rows[data.tool]) steps.append(rows[data.tool] = el("li"));
        rows[data.tool].dataset.state = data.state;
        rows[data.tool].textContent = (STEP_NAMES[data.tool] ?? data.tool)
          + ({ retrying: ", trying again", failed: ", failed" }[data.state] ?? "");
      } else if (name === "delta") {
        written += data.text;
        renderText(answer, written);
      } else if (name === "error") {
        throw new Error(data.message);
      } else if (name === "done") {
        finished = true;
        renderText(answer, data.message);
        showOutcome(item, data, body);
        $("announce").textContent = data.message;
      }
      scrollDown();
      await inside.pause(name, data);
    }
    if (!finished) throw new Error("The connection was lost before the answer finished.");
  } catch (error) {
    if (mySession !== session) return;
    const message = error instanceof TypeError ? "Can't reach the server. Is it still running?" : error.message;
    inside.stop();
    item.append(el("p", "status failed", message), actions(button("Try again", () => send(null, body))));
    $("announce").textContent = message;
    scrollDown();
  } finally {
    if (mySession === session) {
      setBusy(false);
      $("input").focus();
    }
  }
}

function actions(...buttons) {
  const row = el("div", "actions");
  row.append(...buttons);
  return row;
}

function showOutcome(item, reply, body) {
  workflowId = reply.status === "awaiting_input" ? reply.workflow_id : null;
  if (reply.sources.length) {
    const details = el("details");
    details.append(el("summary", "", `Sources (${reply.sources.length})`));
    for (const s of reply.sources) {
      details.append(el("p", "", `${s.source}, paragraph ${s.paragraph}, version ${s.version}: “${s.quote}”`));
    }
    item.append(details);
  }
  const status = STATUS_NAMES[reply.status];
  if (status) item.append(el("p", `status ${reply.status}`, status));
  if (reply.awaiting_confirmation) {
    item.append(actions(button("Yes, send it", () => send("yes"), "primary"), button("No", () => send("no"))));
  } else if (reply.status === "failed") {
    item.append(actions(button("Try again", () => send(null, body))));
  } else if (reply.status === "pending_approval") {
    const check = button("Check for a decision", async () => {
      check.disabled = true;
      try {
        const now = await (await api("GET", `/assistant/workflows/${reply.workflow_id}`)).json();
        result.textContent = now.status === "pending_approval" ? "No decision yet." : now.message;
      } catch (error) {
        result.textContent = error.message;
      }
      check.disabled = false;
    });
    const result = el("p", "status");
    const row = el("div");
    row.append(check, result);
    item.append(row);
  }
}

async function loadApprovals() {
  const mySession = session;
  const list = $("approval-list");
  try {
    const items = await (await api("GET", "/approvals")).json();
    if (mySession !== session) return;
    list.replaceChildren(...items.map(approvalRow));
    if (!items.length) list.append(el("li", "", "Nothing is waiting."));
  } catch (error) {
    list.replaceChildren(el("li", "", error.message));
  }
}

function approvalRow(a) {
  const row = el("li");
  row.append(el("strong", "", `${a.kind === "change" ? "Change" : "Cancellation"} of ${a.booking_id}`),
    el("p", "", `Requested by ${a.requested_by}: “${a.customer_request}”`));
  if (a.estimate) {
    const { refund_min_bdt: low, refund_max_bdt: high, explanation } = a.estimate;
    const amount = low === null ? "" : `Estimated refund BDT ${low === high ? low : `${low} to ${high}`}. `;
    row.append(el("p", "", amount + explanation));
  }
  const decide = async (decision) => {
    buttons.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try {
      const done = await (await api("POST", `/approvals/${a.approval_id}/decision`, { decision })).json();
      buttons.replaceWith(el("p", "status", `Recorded as ${done.status}. The booking itself is unchanged.`));
    } catch (error) {
      buttons.replaceWith(el("p", "status failed", error.message));
    }
  };
  const buttons = el("div", "row-actions");
  buttons.append(button("Approve", () => decide("approve"), "primary"), " ", button("Reject", () => decide("reject")));
  row.append(buttons);
  return row;
}

function newChat() {
  session += 1;
  workflowId = null;
  setBusy(false);
  $("log").replaceChildren();
  inside.clear();
  $("empty").hidden = false;
  $("suggestions").replaceChildren(...(SUGGESTIONS[$("user").value] ?? []).map((s) => button(s, () => send(s))));
  $("input").focus();
}

async function signIn() {
  token = null;
  newChat();
  const mySession = session;
  const user = $("user").value;
  $("approvals").hidden = true;
  try {
    const data = await (await api("POST", "/demo/login", { user_id: user })).json();
    if (mySession !== session) return;
    token = data.token;
    if (user === "ops-lead") {
      $("approvals").hidden = false;
      loadApprovals();
    }
  } catch (error) {
    $("log").replaceChildren(el("li", "status failed", "Could not sign in. Is the server running?"));
  }
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text || busy || !token) return;
  $("input").value = "";
  $("input").style.height = "auto";
  send(text);
});
$("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("form").requestSubmit();
  }
});
$("input").addEventListener("input", (event) => {
  event.target.style.height = "auto";
  event.target.style.height = `${event.target.scrollHeight + 2}px`;
});
$("user").addEventListener("change", signIn);
$("new").addEventListener("click", newChat);
$("refresh").addEventListener("click", loadApprovals);

(async () => {
  const users = await (await fetch("/demo/users")).json();
  $("user").replaceChildren(...users.map((u) => {
    const option = el("option", "", `${u.user_id}: ${u.label}`);
    option.value = u.user_id;
    return option;
  }));
  signIn();
})();
