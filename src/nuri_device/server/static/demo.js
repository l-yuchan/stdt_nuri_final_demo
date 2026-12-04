"use strict";

const $ = (id) => document.getElementById(id);
const api = "/api/demo";
const screens = Object.fromEntries(["start", "question", "busy", "result"].map((name) => [name, $(`${name}-screen`)]));
const answer = $("answer");
const ticketImage = $("ticket-image");
const pdf = $("print-ticket");
const startError = $("start-error");
const answerError = $("answer-error");
const voiceStatus = $("voice-status");
const voiceError = $("voice-error");
const printStatus = $("print-status");
const ticketStatus = $("ticket-status");
const characterImage = $("character-image");
const characterName = $("character-name");

let catalog = null;
let screen = "start";
let answers = [];
let questionIndex = 0;
let composing = false;
let refreshRequired = false;
let take = null;
let pageActive = true;
let sessionId = null;
let entry = null;
let openingSession = false;
let printTarget = null;
let printBusy = false;

class RequestError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : "");
    this.status = status;
  }
}

async function requestJSON(endpoint = "", method = "GET", payload) {
  const response = await fetch(`${api}${endpoint}`, payload === undefined ? { method, cache: "no-store" } : {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await response.json().then((body) => body.detail, () => null);
    throw new RequestError(response.status, detail);
  }
  return response.status === 204 ? undefined : response.json();
}

function sendOnExit(endpoint, payload) {
  void fetch(`${api}/${endpoint}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    keepalive: true,
  }).catch(() => {});
}

function cancelSession(id) {
  if (id !== null) sendOnExit("reset", { session_id: id });
}

function cancelRecording(id) {
  sendOnExit("voice/cancel", { recording_id: id });
}

function showScreen(next, focusTarget) {
  if (screen !== next) {
    screens[screen].hidden = true;
    screens[next].hidden = false;
    screen = next;
  }
  focusTarget?.focus();
}

function canEnter() {
  return pageActive && screen === "start" && entry === null && !openingSession;
}

function startCamera() {
  demoCamera.start({
    onTicket(code) {
      if (!canEnter()) return false;
      void enterSession(() => code);
      return true;
    },
    onPresence() {
      if (!canEnter()) return false;
      void requestJSON("/presence", "POST").catch((error) => {
        if (canEnter() && error.status === 503) startError.textContent = error.message;
      });
      return true;
    },
  });
}

async function openSession(operation, kind) {
  // Serialize session creation even when the visitor abandons the pending request.
  openingSession = true;
  try {
    const { session_id: id } = await requestJSON("/session", "POST", { kind });
    if (entry === operation) operation.id = id;
    else cancelSession(id);
  } finally {
    openingSession = false;
  }
}

async function enterSession(readCode) {
  if (!canEnter()) return;
  const operation = { id: null };
  entry = operation;
  startError.textContent = "";
  const replay = Boolean(readCode);
  let decoding = replay;
  let loading = false;
  try {
    let code;
    if (replay) {
      code = await readCode();
      if (entry !== operation || code === null) return;
      decoding = false;
    } else if (!catalog) {
      loading = true;
      const data = await requestJSON();
      if (entry !== operation) return;
      catalog = data;
      loading = false;
    }

    await openSession(operation, replay ? "replay" : "interview");
    if (entry !== operation) return;
    const result = replay
      ? await requestJSON("/replay", "POST", { session_id: operation.id, code })
      : null;
    if (entry !== operation) return;
    sessionId = operation.id;
    if (result) showResult(result);
    else showQuestion();
  } catch (error) {
    if (entry !== operation) return;
    cancelSession(operation.id);
    if (decoding && error instanceof Error) startError.textContent = error.message;
    else if (loading) startError.textContent = "질문을 불러오지 못했습니다. 시작 버튼을 눌러 다시 시도해 주세요.";
    else if (!replay) startError.textContent = "검사를 시작하지 못했습니다. 시작 버튼을 눌러 다시 시도해 주세요.";
    else if (error.status === 404) startError.textContent = "티켓이 만료되었거나 없습니다. 다른 티켓을 읽어 주세요.";
    else startError.textContent = "티켓을 불러오지 못했습니다. QR을 다시 읽어 주세요.";
  } finally {
    if (entry === operation) entry = null;
  }
}

function setAnswerError(message = "", invalid = false) {
  answerError.textContent = message;
  if (invalid) answer.setAttribute("aria-invalid", "true");
  else answer.removeAttribute("aria-invalid");
}

function updateAnswerLock() {
  answer.readOnly = refreshRequired || take !== null;
}

function showQuestion() {
  const { title, prompt } = catalog.interview.questions[questionIndex];
  $("question-title").textContent = title;
  $("question-prompt").textContent = prompt;
  answer.value = answers[questionIndex] ?? "";
  voiceError.textContent = "";
  setAnswerError();
  showScreen("question", answer);
}

function clearAnswers() {
  answers = [];
  questionIndex = 0;
  composing = false;
  refreshRequired = false;
  answer.value = "";
  setAnswerError();
  voiceError.textContent = "";
  updateAnswerLock();
}

function canEditAnswer() {
  return sessionId !== null && screen === "question" && !composing && !answer.readOnly;
}

function advance() {
  if (!canEditAnswer()) return;
  answers[questionIndex] = answer.value.trim() || null;
  if (questionIndex + 1 === catalog.interview.questions.length) {
    void submitInterview();
  } else {
    questionIndex += 1;
    showQuestion();
  }
}

function previousQuestion() {
  if (!canEditAnswer() || questionIndex === 0) return;
  answers[questionIndex] = answer.value.trim() || null;
  questionIndex -= 1;
  showQuestion();
}

async function submitInterview() {
  if (!answers.some(Boolean)) {
    setAnswerError("한 가지 이상 답해 주세요.", true);
    answer.focus();
    return;
  }
  showScreen("busy", $("busy-status"));
  const { version, questions } = catalog.interview;
  const id = sessionId;
  let result;
  try {
    result = await requestJSON("/interview", "POST", {
      session_id: id,
      version,
      answers: questions.map(({ id: questionId }, index) => ({ question_id: questionId, text: answers[index] })),
    });
  } catch (error) {
    if (sessionId !== id) return;
    refreshRequired = error.status === 409;
    updateAnswerLock();
    setAnswerError(refreshRequired
      ? "면담이 종료되었습니다. Enter로 다시 시작해 주세요."
      : "결과를 불러오지 못했습니다. Enter로 다시 시도해 주세요.");
    showScreen("question", answer);
    return;
  }
  if (sessionId === id) showResult(result);
}

function releaseTake() {
  clearTimeout(take.timer);
  take = null;
  voiceStatus.textContent = "";
  updateAnswerLock();
}

async function startVoice() {
  if (!canEditAnswer()) return;
  if (!catalog.voice.available) {
    voiceError.textContent = "녹음할 수 없습니다. 키보드로 입력해 주세요.";
    return;
  }
  const candidate = { phase: "starting", cancelRequested: false };
  take = candidate;
  voiceError.textContent = "";
  voiceStatus.textContent = "마이크 연결 중…";
  updateAnswerLock();
  try {
    const { recording_id: id } = await requestJSON("/voice/start", "POST");
    if (take !== candidate) {
      cancelRecording(id);
      return;
    }
    candidate.id = id;
    candidate.phase = "recording";
    if (candidate.cancelRequested) {
      void finishVoice("cancel");
    } else {
      voiceStatus.textContent = "녹음 중…";
      candidate.timer = setTimeout(() => void finishVoice("stop"), catalog.voice.max_seconds * 1000);
    }
  } catch (error) {
    if (take !== candidate) return;
    releaseTake();
    if (!candidate.cancelRequested) voiceError.textContent = error instanceof RequestError && error.status === 409
      ? error.message || "이전 녹음을 처리 중입니다. 잠시 후 다시 녹음해 주세요."
      : "녹음하지 못했습니다. 마이크를 확인하거나 키보드로 입력해 주세요.";
  }
}

async function finishVoice(action) {
  const candidate = take;
  if (candidate?.phase !== "recording") return;
  candidate.phase = action;
  clearTimeout(candidate.timer);
  voiceStatus.textContent = action === "stop" ? "음성 인식 중…" : "";
  try {
    const response = await requestJSON(`/voice/${action}`, "POST", { recording_id: candidate.id });
    if (take !== candidate || action === "cancel") return;
    const transcript = response.text.trim();
    if (!transcript) {
      voiceError.textContent = "음성을 인식하지 못했습니다. 다시 녹음하거나 키보드로 입력해 주세요.";
      return;
    }
    const previous = answer.value.trimEnd();
    const combined = previous ? `${previous}\n${transcript}` : transcript;
    if (previous && combined.length > answer.maxLength) {
      voiceError.textContent = "답변이 너무 깁니다. 기존 답변을 줄이고 다시 녹음해 주세요.";
      return;
    }
    answer.value = combined.slice(0, answer.maxLength);
    setAnswerError();
    if (combined.length > answer.maxLength) voiceError.textContent = "답변이 잘렸습니다. 내용을 확인해 주세요.";
  } catch (error) {
    if (action === "cancel" || !(error instanceof RequestError)) cancelRecording(candidate.id);
    if (take === candidate) {
      voiceError.textContent = action === "stop"
        ? "음성 인식에 실패했습니다. 다시 녹음하거나 키보드로 입력해 주세요."
        : "취소를 확인하지 못했습니다. 키보드로 입력해 주세요.";
    }
  } finally {
    if (take === candidate) {
      releaseTake();
      answer.focus();
    }
  }
}

function showResult(result) {
  clearAnswers();
  characterImage.src = result.character.image_url;
  characterName.textContent = result.character.name;
  printTarget = result.ticket && { code: result.ticket.code, queue: result.print_queue };
  setDemoReceipt(result);
  showScreen("result", characterName);
}

function setPrintStatus(message = "", error = false) {
  printStatus.classList.toggle("error", error);
  printStatus.textContent = message;
}

function savePDF() {
  if (!pdf.disabled) {
    setPrintStatus();
    pdf.click();
  } else if (!ticketStatus.textContent) {
    setPrintStatus("PDF를 준비 중입니다. 잠시 후 Shift+F8을 눌러 주세요.");
  } else {
    setPrintStatus();
  }
}

async function printReceipt() {
  const target = printTarget;
  if (!target) return;
  if (!target.queue) {
    if (!ticketStatus.textContent) setPrintStatus("프린터가 없습니다. Shift+F8로 PDF를 저장해 주세요.", true);
    return;
  }
  if (printBusy) return;
  printBusy = true;
  setPrintStatus("인쇄 요청 중…");
  try {
    await requestJSON("/print", "POST", { session_id: sessionId, code: target.code });
    if (target === printTarget) setPrintStatus("인쇄 접수");
  } catch (error) {
    if (target === printTarget) {
      const message = error instanceof RequestError && error.message
        ? error.message : "다시 인쇄하기 전에 인쇄 큐를 확인해 주세요.";
      setPrintStatus(message, true);
    }
  } finally {
    printBusy = false;
  }
}

function leaveToStart(restoreFocus = true) {
  cancelSession(sessionId);
  if (entry && entry.id !== sessionId) cancelSession(entry.id);
  sessionId = entry = null;
  if (take) {
    if (take.id && take.phase === "recording") cancelRecording(take.id);
    releaseTake();
  }
  clearAnswers();
  if (screen === "result") {
    characterImage.removeAttribute("src");
    characterName.textContent = "";
    printTarget = null;
    setPrintStatus();
    setDemoReceipt(null);
  }
  ticketImage.value = "";
  startError.textContent = "";
  showScreen("start", restoreFocus ? $("start-title") : null);
}

$("start-interview").addEventListener("click", () => void enterSession());
$("pick-ticket-image").addEventListener("click", () => {
  if (canEnter()) ticketImage.click();
});
ticketImage.addEventListener("change", () => {
  const file = ticketImage.files[0];
  ticketImage.value = "";
  if (file) void enterSession(() => readDemoTicketImage(file));
});
answer.addEventListener("compositionstart", () => { composing = true; });
answer.addEventListener("compositionend", () => { composing = false; });
answer.addEventListener("input", () => {
  if (answerError.textContent) setAnswerError();
  if (voiceError.textContent) voiceError.textContent = "";
});

window.addEventListener("keydown", (event) => {
  if (!pageActive || event.defaultPrevented || event.isComposing || event.keyCode === 229 || composing) return;
  if (event.ctrlKey || event.metaKey) return;
  const { key, altKey, shiftKey } = event;

  let command;
  if (altKey) {
    if (!shiftKey && key === "ArrowUp" && screen === "question" && canEditAnswer()) command = previousQuestion;
  } else if (key === "Enter" && !shiftKey) {
    if (screen === "start") {
      if (event.target instanceof HTMLButtonElement) {
        if (event.repeat) event.preventDefault();
        return;
      }
      command = () => void enterSession();
    } else if (screen === "question") command = () => {
      if (refreshRequired) {
        catalog = null;
        leaveToStart();
        void enterSession();
      } else advance();
    };
  } else if (key === "Escape" && !shiftKey) {
    command = () => {
      if (take?.phase === "recording") void finishVoice("cancel");
      else if (take?.phase === "starting") take.cancelRequested = true;
      else if (take?.phase === "stop") releaseTake();
      else if (take?.phase === "cancel") return;
      else leaveToStart();
    };
  } else if (key === "F2" && !shiftKey && screen === "question") {
    command = () => {
      if (take?.phase === "recording") void finishVoice("stop");
      else if (!take) void startVoice();
    };
  } else if (key === "F8" && screen === "result") {
    command = shiftKey ? savePDF : printReceipt;
  }
  if (!command) return;
  event.preventDefault();
  if (!event.repeat) void command();
});

window.addEventListener("pagehide", () => {
  pageActive = false;
  demoCamera.stop();
  leaveToStart(false);
});
window.addEventListener("pageshow", () => {
  if (pageActive) return;
  pageActive = true;
  startCamera();
  $("start-title").focus();
});

startCamera();
