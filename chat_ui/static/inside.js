"use strict";
// Draws what the server reports while it works: a flow of steps, and the raw events.
// It only displays. Everything here comes from the event stream, and nothing is made up.

const inside = (() => {
  const get = (id) => document.getElementById(id);
  // Where each step lives in the code.
  const PARTS = {
    signed_in: ["Check who is asking", "Task D, task_d_api/auth.py"],
    planner: ["Work out what they want", "Task B, task_b_agent/planner.py"],
    search_booking: ["Find the booking and check access", "Task B, task_b_agent/tools.py"],
    get_booking_status: ["Check the booking's status", "Task B, task_b_agent/tools.py"],
    get_booking_policy: ["Search the policies", "Task A, task_a_rag/pipeline.py"],
    calculate_refund: ["Calculate the refund in code", "Task B, task_b_agent/refund.py"],
    confirm: ["Wait for the user's yes", "Task B, task_b_agent/workflow.py"],
    request_human_approval: ["Send it to a human", "Task B, task_b_agent/tools.py"],
    answer: ["Stream the checked answer", "Task D, task_d_api/streaming.py"],
    human: ["A human operator decides", "Task B, task_b_agent/workflow.py"],
  };
  const PAUSE_MS = { signed_in: 500, understood: 800, plan: 500, policy_search: 1100, confirmation: 700 };
  let nodes = {};
  let deltas = null;

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function step(key) {
    if (nodes[key]) return nodes[key];
    const [title, where] = PARTS[key] ?? [key, ""];
    const row = make("li");
    const top = make("div", "top");
    const ms = make("span", "ms");
    const facts = make("div");
    top.append(make("span", "name", title), ms);
    row.append(top, make("div", "where", where), facts);
    get("flow").append(row);
    return nodes[key] = { row, ms, facts };
  }

  function mark(key, state, fact) {
    const node = step(key);
    node.row.dataset.state = state;
    if (fact) node.facts.append(make("p", "fact", fact));
    if (state === "active" || state === "waiting") node.row.scrollIntoView({ block: "nearest" });
    return node;
  }

  function describe(tool, output) {
    switch (tool) {
      case "search_booking": {
        const [b] = output.bookings;
        return output.bookings.length === 1 ? `${b.booking_id}, ${b.pickup_city} to ${b.dropoff_city}`
          : `${output.bookings.length} upcoming bookings`;
      }
      case "get_booking_status": return `${output.booking_status.replace("_", " ")}, ${output.payment_status}`;
      case "get_booking_policy": return `Rules used: ${output.sources.length}`;
      case "calculate_refund": {
        const { refund_min_bdt: low, refund_max_bdt: high } = output;
        return low === null ? "No figure: an operator must work it out"
          : `BDT ${low === high ? low : `${low} to ${high}`}, ${output.hours_before_pickup} hours before pickup`;
      }
      case "request_human_approval":
        return `${output.approval_id}${output.already_existed ? ", which was already open" : ""}`;
      default: return "";
    }
  }

  function showMatches(data) {
    const { facts } = mark("get_booking_policy", "active", `Closest matches. The line marks the cutoff, ${data.cutoff}.`);
    for (const [id, score] of data.passages) {
      const row = make("div", "match");
      row.dataset.id = id;
      const bar = make("span", "bar");
      const fill = make("i");
      const cutoff = make("b");
      fill.style.width = `${Math.max(0, score) * 100}%`;
      cutoff.style.left = `${data.cutoff * 100}%`;
      bar.append(fill, cutoff);
      row.append(make("span", "", id), bar, make("span", "", score.toFixed(2)));
      facts.append(row);
    }
    const checks = {
      answered: "Citations and numbers checked",
      insufficient_evidence: "Not covered, so no answer is given",
      conflicting_evidence: "The policies conflict, so a person must decide",
    }[data.result];
    facts.append(make("p", "fact", data.note ?? checks));
  }

  function markUsed(sources) {
    const used = sources.map((s) => `${s.source.replace(/\.md$/, "")}#p${s.paragraph}`);
    step("get_booking_policy").facts.querySelectorAll(".match").forEach((row) => {
      row.classList.toggle("used", used.some((id) => row.dataset.id === id || row.dataset.id.startsWith(`${id}.`)));
    });
  }

  const trace = {
    signed_in: (d) => mark("signed_in", "done", `${d.user}, role: ${d.role}`),
    understood: (d) => {
      mark("planner", "done", `Intent: ${d.intent.replace("_", " ")}`);
      mark("planner", "done", `Chosen by: ${d.planner}. ${
        d.booking_ids.length ? `Code found ${d.booking_ids.join(", ")}` : "No booking reference in the message"}`);
    },
    confirmation: (d) => mark("confirm", d.answer === "other" ? "skipped" : "done",
      { yes: "Matched “yes” exactly, in code", no: "Matched “no”. Nothing is sent" }[d.answer]
        ?? "Not a yes or no, so it is read as a new message"),
    plan: (d) => {
      for (const tool of d.steps) {
        if (tool === "request_human_approval" && !nodes.confirm) mark("confirm", "pending");
        if (d.done.includes(tool)) mark(tool, "done", "Saved earlier, not repeated");
        else mark(tool, "pending");
      }
    },
    policy_search: showMatches,
    tool: (d) => {
      const node = step(d.tool);
      node.ms.textContent = `${d.ms} ms`;
      if (d.outcome === "ok") {
        node.facts.append(make("p", "fact", describe(d.tool, d.output)));
        if (d.tool === "get_booking_policy") markUsed(d.output.sources);
      } else {
        node.facts.append(make("p", "fact", d.outcome === "no_access" ? "No access. The workflow stops here"
          : `Attempt ${d.attempt}: ${d.outcome}`));
      }
    },
    duplicate: () => mark("answer", "active", "Same request as before, so no new work was done"),
  };

  function finish(reply) {
    if (reply.awaiting_confirmation) {
      mark("confirm", "waiting", "Nothing has been sent yet");
    } else {
      for (const { row } of Object.values(nodes)) {
        if (row.dataset.state === "pending" || row.dataset.state === "active") row.dataset.state = "skipped";
      }
    }
    mark("answer", "done", `Status: ${reply.status.replace("_", " ")}`);
    if (reply.status === "pending_approval") mark("human", "waiting", "The booking is unchanged until then");
  }

  function log(name, data) {
    if (name === "delta") {
      if (!deltas) {
        deltas = { count: 0, text: "", ...record("", "") };
      }
      deltas.count += 1;
      deltas.text += data.text;
      deltas.summary.textContent = `delta × ${deltas.count}: the answer, piece by piece`;
      deltas.body.textContent = deltas.text;
      return;
    }
    const time = data.at_ms === undefined ? "" : `${data.at_ms.toFixed(1).padStart(6)} ms  `;
    const what = { step: `${data.tool} ${data.state}`, trace: `${data.stage}${data.tool ? ` ${data.tool}` : ""}`,
      done: data.status, error: data.code }[name] ?? "";
    record(`${time}${name}: ${what}`, JSON.stringify(data, null, 2));
  }

  function record(title, text) {
    const box = make("details");
    const summary = make("summary", "", title);
    const body = make("pre", "", text);
    box.append(summary, body);
    get("events").append(box);
    return { summary, body };
  }

  function clear() {
    nodes = {};
    deltas = null;
    get("flow").replaceChildren();
    get("events").replaceChildren();
    get("raw").hidden = true;
    get("inside-empty").hidden = false;
  }

  function open(value) {
    get("inside").hidden = !value;
    document.body.classList.toggle("wide", value);
    get("toggle").setAttribute("aria-expanded", String(value));
  }
  get("toggle").addEventListener("click", () => open(get("inside").hidden));
  open(matchMedia("(min-width: 1000px)").matches);

  return {
    clear,
    start() {
      clear();
      get("inside-empty").hidden = true;
      get("raw").hidden = false;
    },
    show(name, data) {
      log(name, data);
      if (name === "trace") trace[data.stage]?.(data);
      else if (name === "step") mark(data.tool, { started: "active", retrying: "active", done: "done", failed: "failed" }[data.state]);
      else if (name === "delta" && deltas.count === 1) mark("answer", "active");
      else if (name === "done") finish(data);
      else if (name === "error") this.stop();
    },
    stop() {
      for (const { row } of Object.values(nodes)) if (row.dataset.state === "active") row.dataset.state = "failed";
    },
    // The work takes milliseconds, too quick to see. Slow motion only delays the drawing.
    pause(name, data) {
      const ms = !get("slow").checked || get("inside").hidden ? 0
        : name === "trace" ? PAUSE_MS[data.stage] ?? 0
          : name === "step" && data.state === "started" ? 450 : 0;
      return ms ? new Promise((resolve) => setTimeout(resolve, ms)) : undefined;
    },
  };
})();
