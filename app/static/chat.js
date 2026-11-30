"use strict";

const KIND_LABELS = {
  tone: "말투가 안 맞아요", lore: "설정과 달라요", ai_leak: "AI처럼 말해요",
  repeat: "같은 말을 반복해요", refusal: "괜히 거절해요", other: "기타",
};
const TIMEOUT_MS = 70000; // the free Render instance can take ~50 s to wake up

const $ = (id) => document.getElementById(id);
let sessionId = null;
let sending = false;

function store(key, value) {
  try { value === undefined ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch (_) {}
}
function recall(key) {
  try { return localStorage.getItem(key) || ""; } catch (_) { return ""; }
}

async function post(path, body) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    let data = null;
    if (res.status !== 204) {
      try { data = await res.json(); } catch (_) { data = null; }
    }
    return { status: res.status, data };
  } finally {
    clearTimeout(timer);
  }
}

function detail(data, fallback) {
  return data && typeof data.detail === "string" ? data.detail : fallback;
}

function addLine(role, text, { turnId = null, failed = false } = {}) {
  const li = document.createElement("li");
  li.className = `line ${role === "user" ? "user" : "char"}${failed ? " failed" : ""}`;
  const p = document.createElement("p");
  p.textContent = text;
  li.appendChild(p);
  if (role !== "user" && turnId !== null) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "flag-btn";
    btn.textContent = "어색해요";
    btn.addEventListener("click", () => openFlag(li, btn, turnId));
    li.appendChild(btn);
  }
  $("lines").appendChild(li);
  li.scrollIntoView({ block: "end", behavior: "smooth" });
  return li;
}

function openFlag(li, btn, turnId) {
  if (li.querySelector(".flag-panel")) return;
  const panel = $("flag-template").content.firstElementChild.cloneNode(true);
  const save = panel.querySelector(".flag-save");
  let kind = null;
  panel.querySelectorAll(".kinds button").forEach((b) => {
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", "false");
    b.addEventListener("click", () => {
      panel.querySelectorAll(".kinds button").forEach((o) => o.setAttribute("aria-checked", "false"));
      b.setAttribute("aria-checked", "true");
      kind = b.dataset.kind;
      save.disabled = false;
    });
  });
  panel.querySelector(".flag-cancel").addEventListener("click", () => { panel.remove(); btn.hidden = false; });
  save.addEventListener("click", async () => {
    save.disabled = true;
    save.textContent = "남기는 중…";
    const note = panel.querySelector(".flag-note").value.trim();
    try {
      const { status, data } = await post("/api/flag", { session_id: sessionId, turn_id: turnId, kind, note });
      if (status !== 204) throw new Error(detail(data, "표시를 남기지 못했어요."));
      panel.remove();
      btn.remove();
      li.classList.add("flagged");
      const done = document.createElement("span");
      done.className = "flag-done";
      done.textContent = `표시함: ${KIND_LABELS[kind]}`;
      li.appendChild(done);
    } catch (err) {
      save.disabled = false;
      save.textContent = "다시 남기기";
      panel.querySelector(".flag-q").textContent = err.name === "AbortError" ? "연결이 늦어요. 다시 눌러 주세요." : err.message;
    }
  });
  btn.hidden = true;
  li.appendChild(panel);
  panel.querySelector(".kinds button").focus();
}

$("start-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const tester = $("tester").value.trim();
  const code = $("code").value.trim();
  const err = $("start-error");
  err.hidden = true;
  $("start-btn").disabled = true;
  $("start-btn").textContent = "연결하는 중… (처음엔 1분쯤 걸릴 수 있어요)";
  try {
    const { status, data } = await post("/api/session", { tester, code: code || null });
    if (status !== 200) throw new Error(detail(data, "대화를 시작하지 못했어요. 잠시 뒤 다시 눌러 주세요."));
    sessionId = data.session_id;
    store("charchat.tester", tester);
    $("version").textContent = `프롬프트 ${data.prompt_version}`;
    $("version").hidden = false;
    $("start").hidden = true;
    $("talk").hidden = false;
    $("composer").hidden = false;
    if (data.first_message) addLine("assistant", data.first_message);
    $("message").focus();
  } catch (ex) {
    err.textContent = ex.name === "AbortError" ? "서버가 깨어나는 데 오래 걸려요. 한 번 더 눌러 주세요." : ex.message;
    err.hidden = false;
  } finally {
    $("start-btn").disabled = false;
    $("start-btn").textContent = "대화 시작";
  }
});

async function send() {
  const box = $("message");
  const text = box.value.trim();
  if (!text || sending || !sessionId) return;
  sending = true;
  $("send").disabled = true;
  box.value = "";
  resize();
  addLine("user", text);
  $("typing").hidden = false;
  try {
    const { status, data } = await post("/api/chat", { session_id: sessionId, message: text });
    if (status === 200 && data.fallback) {
      addLine("assistant", data.text, { failed: true });
    } else if (status === 200) {
      addLine("assistant", data.text, { turnId: data.turn_id });
    } else if (status === 404) {
      addLine("assistant", "대화가 끊겼어요. 페이지를 새로 고쳐 다시 시작해 주세요.", { failed: true });
    } else {
      addLine("assistant", detail(data, "보내지 못했어요. 다시 보내 주세요."), { failed: true });
      box.value = text;
    }
  } catch (ex) {
    addLine("assistant", "연결이 끊겼어요. 다시 보내 주세요.", { failed: true });
    box.value = text;
  } finally {
    $("typing").hidden = true;
    sending = false;
    $("send").disabled = false;
    resize();
  }
}

function resize() {
  const box = $("message");
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
}

$("composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
$("message").addEventListener("input", resize);
$("message").addEventListener("keydown", (e) => {
  // Enter sends on desktop; Shift+Enter or an unfinished Korean IME composition does not.
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229 && !matchMedia("(pointer: coarse)").matches) {
    e.preventDefault();
    send();
  }
});

$("tester").value = recall("charchat.tester");
