"use strict";

const $ = (id) => document.getElementById(id);
const api = "/api/demo";
const portsApi = `${api}/arduino-ports`;
const screens = {
  start: $("start-screen"),
  question: $("question-screen"),
  busy: $("busy-screen"),
  result: $("result-screen"),
};
const ui = {
  modeLabel: $("mode-label"),
  answerMethod: $("answer-method"),
  intro: $("interview-intro"),
  start: $("start-interview"),
  startStatus: $("interview-start-status"),
  scan: $("scan-ticket"),
  ticketImage: $("ticket-image"),
  scanStatus: $("scan-status"),
  reload: $("retry-catalog"),
  progress: $("question-progress"),
  progressLabel: $("question-progress-label"),
  questionTitle: $("question-title"),
  questionPrompt: $("question-prompt"),
  answer: $("answer"),
  voiceControls: $("voice-controls"),
  voiceStart: $("voice-start"),
  voiceStop: $("voice-stop"),
  voiceCancel: $("voice-cancel"),
  voiceContinue: $("voice-continue"),
  voiceStatus: $("voice-status"),
  voiceError: $("voice-error"),
  answerError: $("answer-error"),
  previous: $("previous-question"),
  skip: $("skip-question"),
  next: $("next-question"),
  retry: $("retry-interview"),
  resultKind: $("result-kind"),
  characterImage: $("character-image"),
  characterName: $("character-name"),
  firstArea: $("first-area"),
  secondArea: $("second-area"),
  activities: $("activity-list"),
  map: $("activity-map"),
  mapHeading: $("map-heading"),
  mapDescription: $("map-description"),
  mapPoints: $("map-points"),
  ledUnavailable: $("led-unavailable"),
};

let catalog = null;
let screen = "start";
let answers = [];
let questionIndex = 0;
let composing = false;
let retryMode = null;
let take = null;
let pageActive = true;
let pageGeneration = 0;
let sessionId = null;
let entry = null;
let openingSession = false;
let resetId = null;

class RequestError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : "");
    this.status = status;
  }
}

async function requestJSON(url, method = "GET", payload) {
  const response = await fetch(url, payload === undefined ? { method, cache: "no-store" } : {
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

function messageFor(error, fallback) {
  return error instanceof RequestError && error.message ? error.message : fallback;
}

function showScreen(next, focusTarget) {
  if (screen !== next) {
    screens[screen].hidden = true;
    screens[next].hidden = false;
    screen = next;
  }
  updateLedControls();
  focusTarget?.focus();
}

function setStatus(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

function setWelcomeStatus(element, text = "", error = false) {
  element.classList.toggle("error", error);
  setStatus(element, text);
}

function updateWelcomeControls() {
  const blocked = !pageActive || screen !== "start" || entry !== null || openingSession || resetBusy;
  ui.start.disabled = blocked || !catalog;
  ui.scan.disabled = blocked;
  ui.reload.disabled = blocked;
  resetRetry.disabled = blocked;
  resetRetry.hidden = resetId === null || resetBusy;
}

function arduinoEnabled() {
  return catalog?.arduino === true;
}

function updateCapabilities() {
  const voice = catalog?.voice?.available;
  ui.modeLabel.textContent = voice ? "음성 · 키보드 면담 데모" : catalog ? "키보드 면담 데모" : "면담 데모";
  ui.answerMethod.textContent = voice ? "말하거나 키보드로 입력" : "키보드로 입력";
  ui.voiceControls.hidden = !voice;

  const arduino = arduinoEnabled();
  operatorFooter.hidden = !arduino;
  if (arduino && ledPollTimer === null) {
    ledPollTimer = setInterval(refreshLed, 3000);
  } else if (!arduino && ledPollTimer !== null) {
    clearInterval(ledPollTimer);
    ledPollTimer = null;
  }
}

async function loadCatalog() {
  const restoreFocus = document.activeElement === ui.reload;
  const generation = pageGeneration;
  ui.start.disabled = true;
  ui.reload.hidden = true;
  ui.intro.classList.remove("error");
  ui.intro.textContent = "면담 질문을 불러오는 중입니다.";
  try {
    const data = await requestJSON(api);
    if (generation !== pageGeneration) return;
    catalog = data;
  } catch {
    if (generation !== pageGeneration) return;
    ui.intro.classList.add("error");
    ui.intro.textContent = "면담 질문을 불러오지 못했습니다. 다시 시도해 주세요.";
    ui.reload.hidden = false;
    if (restoreFocus && !ui.reload.disabled) ui.reload.focus();
    return;
  }
  ui.intro.textContent = catalog.interview.intro;
  const questionCount = catalog.interview.questions.length;
  updateCapabilities();
  $("question-count").textContent = `${questionCount}개`;
  ui.progress.max = questionCount;
  updateLedControls();
  void refreshLed();
  if (restoreFocus && !ui.start.disabled) ui.start.focus();
}

async function openSession(operation, kind) {
  // An older /session request must settle before this page can open another one.
  openingSession = true;
  try {
    const { session_id: id } = await requestJSON(`${api}/session`, "POST", { kind });
    if (entry === operation) operation.id = id;
    else cancelSession(id);
  } finally {
    openingSession = false;
    if (pageActive && entry !== operation) updateLedControls();
  }
}

async function enterSession(kind, file) {
  const replay = kind === "replay";
  const control = replay ? ui.scan : ui.start;
  const status = replay ? ui.scanStatus : ui.startStatus;
  if (control.disabled) return;

  const operation = { id: null };
  entry = operation;
  updateLedControls();
  setWelcomeStatus(ui.startStatus, replay ? "" : "면담을 시작하는 중입니다.");
  setWelcomeStatus(ui.scanStatus, replay ? "이미지에서 QR 코드를 읽는 중입니다." : "");
  let decoding = replay;
  try {
    let code;
    if (replay) {
      code = await readDemoTicketImage(file);
      if (entry !== operation) return;
      decoding = false;
      setWelcomeStatus(status, "저장된 안내를 찾는 중입니다.");
    }
    await openSession(operation, kind);
    if (entry !== operation) return;

    let result;
    if (replay) {
      result = await requestJSON(`${api}/replay`, "POST", { session_id: operation.id, code });
      if (entry !== operation) return;
    }
    sessionId = operation.id;
    resetId = null;
    setWelcomeStatus(resetStatus);
    setWelcomeStatus(status);
    invalidateLedRefresh();
    if (replay) showResult(result, true);
    else showQuestion();
  } catch (error) {
    if (entry !== operation) return;
    cancelSession(operation.id);
    const fallback = !replay ? "면담을 시작하지 못했습니다. 다시 시도해 주세요."
      : error instanceof RequestError && error.status === 404 ? "저장된 영수증이 없거나 보관 시간이 지났습니다."
        : "영수증을 불러오지 못했습니다. QR 이미지를 다시 선택해 주세요.";
    setWelcomeStatus(status, decoding && error instanceof Error ? error.message : messageFor(error, fallback), true);
  } finally {
    if (entry === operation) {
      entry = null;
      updateLedControls();
      if (screen === "start" && document.activeElement === document.body) control.focus();
    }
  }
}

function setAnswerFeedback(message = "", { invalid = false, retry = null } = {}) {
  retryMode = retry;
  ui.answerError.textContent = message;
  if (invalid) ui.answer.setAttribute("aria-invalid", "true");
  else ui.answer.removeAttribute("aria-invalid");
  ui.retry.hidden = retry === null;
  ui.next.hidden = retry !== null;
  ui.retry.textContent = retry === "refresh" ? "새 질문으로 다시 시작" : "결과 다시 요청";
  updateQuestionControls();
}

function updateQuestionControls() {
  const stale = retryMode === "refresh";
  const locked = stale || take !== null;
  ui.answer.readOnly = locked;
  ui.previous.disabled = locked || questionIndex === 0;
  ui.skip.disabled = locked;
  ui.next.disabled = locked;
  ui.retry.disabled = take !== null;
  ui.voiceStart.disabled = locked || !catalog?.voice?.available;
  ui.voiceStop.disabled = take?.phase !== "recording";
  ui.voiceCancel.disabled = take?.phase !== "recording";
  ui.voiceContinue.hidden = take?.phase !== "stop";
}

function voiceFeedback(status = "", error = "") {
  setStatus(ui.voiceStatus, status);
  setStatus(ui.voiceError, error);
}

function currentTake(candidate) {
  return take === candidate && sessionId === candidate.sessionId && screen === "question"
    && questionIndex === candidate.questionIndex;
}

function releaseTake() {
  clearTimeout(take.timer);
  take = null;
  updateQuestionControls();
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

async function startVoice() {
  if (!canEditAnswer() || !catalog.voice?.available) return;
  const candidate = { phase: "starting", questionIndex, sessionId };
  take = candidate;
  updateQuestionControls();
  voiceFeedback("노트북 마이크를 여는 중입니다.");
  try {
    const { recording_id: id } = await requestJSON(`${api}/voice/start`, "POST");
    if (!currentTake(candidate)) {
      cancelRecording(id);
      return;
    }
    candidate.id = id;
    candidate.phase = "recording";
    const seconds = catalog.voice.max_seconds;
    candidate.deadline = Date.now() + seconds * 1000;
    candidate.timer = setTimeout(() => void finishVoice("stop", true), seconds * 1000);
    updateQuestionControls();
    voiceFeedback(`녹음 중입니다. 한국어로 말씀해 주세요. 최대 ${seconds}초입니다.`);
    if (document.activeElement === document.body || document.activeElement === ui.voiceStart) ui.voiceStop.focus();
  } catch (error) {
    if (!currentTake(candidate)) return;
    releaseTake();
    voiceFeedback("", messageFor(error, "녹음을 시작하지 못했습니다. 운영자에게 노트북 마이크 연결을 확인해 달라고 하거나 키보드로 입력해 주세요."));
    if (document.activeElement === document.body) ui.answer.focus();
  }
}

async function finishVoice(action, automatic = false) {
  const candidate = take;
  if (!candidate || !currentTake(candidate) || candidate.phase !== "recording") return;
  const stopping = action === "stop";
  const active = document.activeElement;
  const restoreFocus = active === ui.voiceStop || active === ui.voiceCancel;
  candidate.phase = action;
  clearTimeout(candidate.timer);
  updateQuestionControls();
  voiceFeedback(stopping
    ? `${automatic ? "녹음 시간에 도달했습니다. " : ""}음성을 글로 바꾸는 중입니다.`
    : "녹음을 취소하는 중입니다.");
  if (stopping && restoreFocus) ui.voiceContinue.focus();
  try {
    const response = await requestJSON(`${api}/voice/${action}`, "POST", { recording_id: candidate.id });
    if (!currentTake(candidate)) return;
    if (!stopping) {
      voiceFeedback("녹음을 취소했습니다. 입력해 둔 답변은 그대로입니다.");
    } else if (!response.text.trim()) {
      voiceFeedback("", "인식된 말이 없습니다. 다시 녹음하거나 키보드로 입력해 주세요.");
    } else {
      const previous = ui.answer.value.trimEnd();
      const transcript = response.text.trim();
      const combined = previous ? `${previous}\n${transcript}` : transcript;
      if (combined.length > ui.answer.maxLength && previous) {
        voiceFeedback("", `인식한 음성을 더하면 답변이 ${ui.answer.maxLength}자를 넘습니다. 기존 답변을 줄인 뒤 다시 녹음해 주세요.`);
      } else {
        ui.answer.value = combined.slice(0, ui.answer.maxLength);
        setAnswerFeedback();
        voiceFeedback(combined.length > ui.answer.maxLength
          ? `인식한 음성을 처음 ${ui.answer.maxLength}자까지 넣었습니다. 답변을 확인하고 수정한 뒤 다음으로 넘어가세요.`
          : "인식한 음성을 답변에 넣었습니다. 확인하고 수정한 뒤 다음으로 넘어가세요.");
      }
    }
  } catch (error) {
    if (!currentTake(candidate)) return;
    if (!stopping) cancelRecording(candidate.id);
    voiceFeedback("", messageFor(error, stopping
      ? "음성을 글로 바꾸지 못했습니다. 다시 녹음하거나 키보드로 입력해 주세요."
      : "녹음 취소를 확인하지 못했습니다. 입력해 둔 답변은 그대로이며, 키보드로 계속할 수 있습니다."));
  } finally {
    if (currentTake(candidate)) {
      const focused = document.activeElement;
      const focusAnswer = focused === ui.voiceContinue || (restoreFocus && focused === document.body);
      releaseTake();
      if (focusAnswer) ui.answer.focus();
    }
  }
}

function showQuestion() {
  const { questions } = catalog.interview;
  const question = questions[questionIndex];
  const position = questionIndex + 1;
  ui.progress.value = position;
  ui.progressLabel.textContent = `질문 ${position} / ${questions.length}`;
  ui.questionTitle.textContent = question.title;
  ui.questionPrompt.textContent = question.prompt;
  ui.answer.value = answers[questionIndex] ?? "";
  ui.next.textContent = position === questions.length ? "결과 보기" : "다음";
  setAnswerFeedback();
  voiceFeedback(catalog.voice?.available ? "노트북 마이크로 녹음한 뒤 답변을 수정할 수 있습니다." : "");
  showScreen("question", ui.answer);
}

function clearAnswers() {
  answers = [];
  questionIndex = 0;
  composing = false;
  ui.answer.value = "";
  setAnswerFeedback();
}

function canEditAnswer() {
  return sessionId !== null && screen === "question" && !composing && retryMode !== "refresh" && take === null;
}

function advance(skip) {
  if (!canEditAnswer()) return;
  const text = skip ? null : ui.answer.value.trim();
  if (text === "") {
    setAnswerFeedback("답변을 입력하거나 기억나지 않으면 건너뛰어 주세요.", { invalid: true });
    ui.answer.focus();
    return;
  }
  answers[questionIndex] = text;
  if (skip) ui.answer.value = "";
  if (questionIndex + 1 === catalog.interview.questions.length) {
    void submitInterview();
  } else {
    questionIndex += 1;
    showQuestion();
  }
}

async function submitInterview() {
  if (!canEditAnswer()) return;
  if (!answers.some((text) => text !== null)) {
    setAnswerFeedback("모든 질문을 건너뛰었습니다. 이 질문에 답하거나 이전 질문으로 돌아가 한 가지 이상 답해 주세요.", { invalid: true });
    ui.answer.focus();
    return;
  }
  invalidateLedRefresh();
  showScreen("busy", $("busy-title"));
  const { version, questions } = catalog.interview;
  const id = sessionId;
  let result;
  try {
    result = await requestJSON(`${api}/interview`, "POST", {
      session_id: id,
      version,
      answers: questions.map(({ id }, index) => ({ question_id: id, text: answers[index] })),
    });
  } catch (error) {
    if (sessionId !== id) return;
    const stale = error instanceof RequestError && error.status === 409;
    setAnswerFeedback(messageFor(error, "결과를 불러오지 못했습니다. 답변은 이 화면에 남아 있으니 다시 시도해 주세요."), {
      retry: stale ? "refresh" : "submit",
    });
    showScreen("question", ui.retry);
    return;
  }
  if (sessionId === id) showResult(result);
}

function showResult(result, replay = false) {
  clearAnswers();
  renderResult(result, replay);
  showScreen("result", $("result-title"));
  void refreshLed();
}

function svg(tag, attrs = {}) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attrs)) element.setAttribute(name, value);
  return element;
}

function buildMap(layout, activities) {
  const indices = new Map();
  for (const [index, { id }] of activities.entries()) indices.set(id, index);
  const description = [];
  const points = document.createDocumentFragment();
  ui.mapHeading.textContent = `${layout.floor} 임시 안내도`;
  ui.map.setAttribute("viewBox", layout.viewBox.join(" "));
  for (const { id, x, y } of layout.spots) {
    const point = svg("g", { class: "map-spot", "data-id": id });
    const index = indices.get(id);
    const title = svg("title");
    title.textContent = index === undefined ? `활동 ${id}` : `${id}. ${activities[index].title}`;
    const circle = svg("circle", { cx: x, cy: y, r: 16 });
    const label = svg("text", { x, y });
    if (index !== undefined) {
      const order = index + 1;
      point.dataset.order = order;
      point.classList.add(index === 0 ? "is-primary" : "is-secondary");
      label.textContent = order;
      description[index] = `${order}. ${activities[index].title}`;
    }
    point.append(title, circle, label);
    points.append(point);
  }
  ui.mapPoints.replaceChildren(points);
  ui.mapDescription.textContent = `지도에 표시한 추천 순서: ${description.join(", ")}`;
}

function renderResult(result, replay) {
  const { character, recommendation, led, layout, led_unavailable: unavailable } = result;
  ui.resultKind.textContent = replay ? "영수증 다시 보기" : "면담 결과";
  ui.characterImage.alt = `상상이 ${character.name}`;
  ui.characterImage.dataset.characterId = character.id;
  ui.characterImage.src = character.image_url;
  ui.characterName.textContent = character.name;
  ui.firstArea.textContent = character.first_area;
  ui.secondArea.textContent = character.second_area;
  $("recommendation-status").hidden = !recommendation.provisional;

  const activities = [recommendation.primary, ...recommendation.secondary];
  const items = document.createDocumentFragment();
  for (const [index, activity] of activities.entries()) {
    const order = index + 1;
    const item = document.createElement("li");
    item.dataset.id = activity.id;
    const badge = document.createElement("span");
    badge.className = "activity-number";
    badge.setAttribute("aria-hidden", "true");
    badge.textContent = order;
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = activity.title;
    const blurb = document.createElement("p");
    blurb.className = "quiet";
    blurb.textContent = activity.blurb;
    copy.append(title, blurb);
    item.append(badge, copy);
    items.append(item);
  }
  ui.activities.replaceChildren(items);
  buildMap(layout, activities);
  setStatus(ui.ledUnavailable, unavailable.length
    ? `저장 당시와 LED 배선 설정이 달라 활동 ${unavailable.length}개를 LED 표시 대상에서 제외했습니다. 화면 안내도를 이용해 주세요.`
    : "");
  renderLed(led);
  setDemoReceipt(result);
}

function clearResult() {
  ui.characterImage.removeAttribute("src");
  ui.characterImage.alt = "";
  delete ui.characterImage.dataset.characterId;
  ui.characterName.textContent = "";
  ui.firstArea.textContent = "";
  ui.secondArea.textContent = "";
  ui.activities.replaceChildren();
  ui.mapHeading.textContent = "";
  ui.mapDescription.textContent = "";
  ui.mapPoints.replaceChildren();
  setStatus(ui.ledUnavailable, "");
  setDemoReceipt(null);
}

ui.start.addEventListener("click", () => void enterSession("interview"));
ui.scan.addEventListener("click", () => {
  if (ui.scan.disabled) return;
  ui.ticketImage.value = "";
  ui.ticketImage.click();
});
ui.ticketImage.addEventListener("change", () => {
  const file = ui.ticketImage.files[0];
  ui.ticketImage.value = "";
  if (file) void enterSession("replay", file);
});
ui.reload.addEventListener("click", loadCatalog);
ui.answer.addEventListener("compositionstart", () => { composing = true; });
ui.answer.addEventListener("compositionend", () => { composing = false; });
ui.answer.addEventListener("input", () => {
  if (ui.answerError.textContent && retryMode !== "refresh") setAnswerFeedback();
});
$("interview-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (retryMode === null) advance(false);
});
ui.skip.addEventListener("click", () => advance(true));
ui.previous.addEventListener("click", () => {
  if (!canEditAnswer() || questionIndex === 0) return;
  answers[questionIndex] = ui.answer.value.trim() || null;
  questionIndex -= 1;
  showQuestion();
});
ui.retry.addEventListener("click", () => {
  if (screen !== "question" || take !== null) return;
  if (retryMode === "submit") {
    void submitInterview();
  } else if (retryMode === "refresh") {
    cancelSession(sessionId);
    sessionId = null;
    clearAnswers();
    catalog = null;
    updateCapabilities();
    $("question-count").textContent = "–";
    showScreen("start", $("start-title"));
    void loadCatalog();
  }
});
ui.voiceStart.addEventListener("click", startVoice);
ui.voiceStop.addEventListener("click", () => void finishVoice("stop"));
ui.voiceCancel.addEventListener("click", () => void finishVoice("cancel"));
ui.voiceContinue.addEventListener("click", () => {
  if (take?.phase !== "stop" || !currentTake(take)) return;
  releaseTake();
  voiceFeedback("음성 인식 결과는 답변에 반영하지 않습니다. 키보드로 계속해 주세요.");
  ui.answer.focus();
});
window.addEventListener("pagehide", () => {
  pageActive = false;
  pageGeneration += 1;
  cancelSession(sessionId);
  if (entry && entry.id !== sessionId) cancelSession(entry.id);
  cancelSession(resetId);
  sessionId = entry = resetId = null;
  resetBusy = false;
  invalidateLedRefresh();
  ledRefreshing = false;
  if (ledBusy) setStatus(ledOperatorStatus, "");
  ledBusy = false;
  if (portsBusy) {
    setStatus(portStatus, "");
    setPortsBusy(false);
  }
  if (take) {
    if (take.id && take.phase !== "stop") cancelRecording(take.id);
    releaseTake();
  }
  clearAnswers();
  clearResult();
  voiceFeedback();
  ui.ticketImage.value = "";
  setWelcomeStatus(ui.startStatus);
  setWelcomeStatus(ui.scanStatus);
  setWelcomeStatus(resetStatus);
  showScreen("start");
});
window.addEventListener("pageshow", () => {
  if (pageActive) return;
  pageActive = true;
  updateLedControls();
  $("start-title").focus();
  if (!catalog) void loadCatalog();
  if (portSettings.open) {
    void scanPorts();
    void refreshLed();
  }
});

const boards = ["A", "B", "C", "D"];
const portSelects = Object.fromEntries(boards.map((board) => [board, $(`port-${board.toLowerCase()}`)]));
const operatorFooter = $("arduino-operator");
const portSettings = $("arduino-settings");
const portStatus = $("port-status");
const portError = $("port-error");
const rescanPorts = $("rescan-ports");
const savePorts = $("save-ports");
const ledApi = `${api}/led`;
const ledStatus = $("led-status");
const resetStatus = $("led-reset-status");
const resetRetry = $("retry-led-reset");
const newInterview = $("new-interview");
const reconnectLed = $("reconnect-led");
const ledOperatorStatus = $("led-operator-status");
const ledOperatorError = $("led-operator-error");
const diagnosticsStatus = $("led-diagnostics-status");
const boardLabels = new Map([
  ["ready", "연결 확인됨"],
  ["unassigned", "USB 포트 미배정"],
  ["offline", "연결 끊김"],
  ["mismatch", "다른 장치 또는 펌웨어 불일치"],
  ["error", "통신 오류"],
  ["disabled", "실제 장치 사용 안 함"],
]);
const diagnostics = Object.fromEntries(boards.map((slot) => {
  const card = document.createElement("li");
  const heading = document.createElement("strong");
  heading.textContent = `보드 ${slot}`;
  const state = document.createElement("p");
  const message = document.createElement("p");
  const identify = document.createElement("button");
  state.className = message.className = "quiet";
  identify.id = `identify-${slot.toLowerCase()}`;
  identify.className = "button button-secondary";
  identify.type = "button";
  identify.textContent = "D2 시험";
  identify.setAttribute("aria-label", `보드 ${slot} D2 LED 시험`);
  identify.disabled = true;
  identify.addEventListener("click", () => void operateLed(slot));
  card.append(heading, state, message, identify);
  $("led-boards").append(card);
  return [slot, { card, state, message, identify }];
}));
let ledSnapshot = null;
let ledPollTimer = null;
let ledRevision = 0;
let ledRefreshing = false;
let ledBusy = false;
let resetBusy = false;
let savedAssignments = null;
let portsBusy = false;

function invalidateLedRefresh() {
  ledRevision += 1;
}

function updateLedControls() {
  updateWelcomeControls();
  const blocked = !pageActive || ledBusy || resetBusy || portsBusy || screen === "busy" || entry !== null;
  const arduino = arduinoEnabled();
  const physical = arduino && ledSnapshot?.backend === "arduino";
  reconnectLed.disabled = blocked || !arduino;
  for (const slot of boards) {
    diagnostics[slot].identify.disabled = blocked || !physical || ledSnapshot.boards[slot]?.state !== "ready";
  }
  savePorts.disabled = blocked || !arduino || savedAssignments === null;
  newInterview.disabled = blocked;
}

function renderLed(snapshot) {
  ledSnapshot = snapshot ?? null;
  const mock = snapshot?.backend === "mock";
  if (arduinoEnabled()) {
    setStatus(diagnosticsStatus, !snapshot ? "LED 보드 상태를 확인하지 못했습니다."
      : "보드가 보고한 상태입니다. 실제 점등 여부는 보드에서 직접 확인해 주세요.");
    for (const slot of boards) {
      const { card, state, message } = diagnostics[slot];
      const board = snapshot?.boards[slot];
      card.dataset.state = board?.state ?? "unknown";
      setStatus(state, `${boardLabels.get(board?.state) ?? "상태 확인 안 됨"}${board?.port ? ` · ${board.port}` : ""}`);
      setStatus(message, board?.message ?? "");
    }
  }

  const activityIds = Array.from(ui.activities.children, (item) => Number(item.dataset.id));
  const total = activityIds.length;
  if (total) {
    const confirmed = activityIds.filter((id) => [1, 2].includes(snapshot?.states[String(id)])).length;
    const unmapped = activityIds.filter((id) => snapshot?.unmapped.includes(id)).length;
    const unmappedNote = unmapped ? ` · LED 배선 미등록 ${unmapped}개` : "";
    setStatus(ledStatus, !snapshot ? "LED 보드 상태를 확인하지 못했습니다. 화면 안내도를 이용해 주세요."
      : mock ? "소프트웨어 표시만 사용합니다. 실제 LED는 이 모드에서 제어하지 않습니다."
        : confirmed === total ? `보드가 보고한 LED 표시 상태를 확인했습니다 (${confirmed}/${total}). 실제 점등 여부는 확인하지 않습니다.`
          : confirmed ? `보드가 보고한 LED 표시 상태를 일부만 확인했습니다 (${confirmed}/${total})${unmappedNote}. 화면 안내도를 이용해 주세요.`
            : `보드 응답으로 확인된 LED 표시 상태가 없습니다 (0/${total})${unmappedNote}. 화면 안내도를 이용해 주세요.`);
  } else {
    setStatus(ledStatus, "");
  }
  updateLedControls();
}

async function refreshLed() {
  if (!arduinoEnabled() || !pageActive || document.hidden || ledRefreshing || ledBusy || resetBusy || portsBusy || screen === "busy"
    || (screen !== "result" && !portSettings.open)) return;
  ledRefreshing = true;
  const generation = pageGeneration;
  const revision = ledRevision;
  try {
    const snapshot = await requestJSON(ledApi);
    if (revision === ledRevision) renderLed(snapshot);
  } catch {
    if (revision === ledRevision) renderLed(null);
  } finally {
    if (generation === pageGeneration) ledRefreshing = false;
  }
}

async function operateLed(slot) {
  const control = slot ? diagnostics[slot].identify : reconnectLed;
  if (!arduinoEnabled() || control.disabled) return;
  const generation = pageGeneration;
  const revision = ++ledRevision;
  ledBusy = true;
  updateLedControls();
  setStatus(ledOperatorError, "");
  setStatus(ledOperatorStatus, slot ? `보드 ${slot}의 D2 LED를 시험하는 중입니다.` : "LED 보드 연결을 다시 확인하는 중입니다.");
  try {
    const snapshot = await requestJSON(`${ledApi}/${slot ? `identify/${slot}` : "reconnect"}`, "POST");
    if (generation !== pageGeneration) return;
    if (revision === ledRevision) renderLed(snapshot);
    if (slot) {
      if (snapshot.backend === "arduino" && snapshot.boards[slot]?.state === "ready") {
        setStatus(ledOperatorStatus, `보드 ${slot}의 D2 시험 명령이 완료되었습니다. LED가 잠깐 켜졌는지 보드에서 직접 확인해 주세요.`);
      } else {
        setStatus(ledOperatorStatus, "");
        setStatus(ledOperatorError, `보드 ${slot}의 D2 시험 완료를 확인하지 못했습니다. 보드 상태를 확인해 주세요.`);
      }
    } else if (snapshot.backend === "arduino") {
      const ready = boards.filter((board) => snapshot.boards[board]?.state === "ready").length;
      setStatus(ledOperatorStatus, `연결이 확인된 보드: ${ready}/${boards.length}. 보드별 상태를 확인해 주세요.`);
    } else {
      setStatus(ledOperatorStatus, "소프트웨어 표시 모드에서는 실제 보드를 연결하지 않습니다.");
    }
  } catch (error) {
    if (generation !== pageGeneration) return;
    if (revision === ledRevision) renderLed(null);
    setStatus(ledOperatorStatus, "");
    setStatus(ledOperatorError, messageFor(error, slot ? `보드 ${slot}의 D2 시험을 확인하지 못했습니다. USB 연결과 보드 상태를 확인해 주세요.`
      : "LED 보드에 다시 연결하지 못했습니다. USB 연결과 포트 배정을 확인해 주세요."));
  } finally {
    if (generation === pageGeneration) {
      ledBusy = false;
      updateLedControls();
      void refreshLed();
    }
  }
}

async function resetLed() {
  const id = resetId;
  if (id === null || resetRetry.disabled) return;
  const generation = pageGeneration;
  resetBusy = true;
  invalidateLedRefresh();
  updateLedControls();
  setWelcomeStatus(resetStatus, "안내도 표시 초기화를 요청하는 중입니다.");
  try {
    const { applied, led: snapshot } = await requestJSON(`${api}/reset`, "POST", { session_id: id });
    if (generation !== pageGeneration || resetId !== id) return;
    if (!applied) {
      resetId = null;
      setWelcomeStatus(resetStatus, "이전 안내는 이미 종료되었습니다.");
      return;
    }
    renderLed(snapshot);
    if (snapshot.backend === "mock") {
      resetId = null;
      setWelcomeStatus(resetStatus, "소프트웨어 표시를 초기화했습니다. 실제 LED는 이 모드에서 제어하지 않습니다.");
    } else if (boards.every((slot) => snapshot.boards[slot]?.state === "ready") && !Object.keys(snapshot.states).length) {
      resetId = null;
      setWelcomeStatus(resetStatus, "모든 LED 보드의 초기화 명령을 확인했습니다.");
    } else {
      setWelcomeStatus(resetStatus, "일부 또는 모든 보드의 LED 초기화 상태를 확인하지 못했습니다. 운영자 설정에서 연결을 확인해 주세요.", true);
    }
  } catch (error) {
    if (generation !== pageGeneration || resetId !== id) return;
    renderLed(null);
    setWelcomeStatus(resetStatus, messageFor(error, "안내도 초기화 요청을 확인하지 못했습니다. 이전 표시가 남아 있을 수 있습니다."), true);
  } finally {
    if (generation === pageGeneration) {
      resetBusy = false;
      updateLedControls();
      if (document.activeElement === $("start-title") || document.activeElement === document.body) {
        const next = resetId !== null ? resetRetry : ui.start.disabled ? ui.scan : ui.start;
        next.focus();
      }
      void refreshLed();
    }
  }
}

newInterview.addEventListener("click", () => {
  if (screen !== "result" || newInterview.disabled) return;
  resetId = sessionId;
  sessionId = null;
  clearResult();
  showScreen("start", $("start-title"));
  void resetLed();
});
resetRetry.addEventListener("click", resetLed);
reconnectLed.addEventListener("click", () => void operateLed());
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  if (take?.phase === "recording" && Date.now() >= take.deadline) void finishVoice("stop", true);
  void refreshLed();
});

function readAssignments() {
  return Object.fromEntries(boards.map((board) => [board, portSelects[board].value || null]));
}

function applyPorts({ assignments, ports }, draft = null) {
  const devices = new Set(ports.map(({ device }) => device));
  for (const board of boards) {
    const select = portSelects[board];
    const saved = assignments[board];
    const selected = draft && draft[board] !== savedAssignments[board] ? draft[board] : saved;
    select.replaceChildren(new Option("배정 안 함", ""));
    for (const { device, description } of ports) {
      const label = description && description !== device ? `${device} · ${description}` : device;
      select.add(new Option(label, device));
    }
    if (saved && !devices.has(saved)) select.add(new Option(`${saved} · 연결 안 됨 (저장됨)`, saved));
    if (selected && selected !== saved && !devices.has(selected)) {
      select.add(new Option(`${selected} · 연결 안 됨 (미저장)`, selected));
    }
    select.value = selected ?? "";
  }
  savedAssignments = assignments;
}

function validatePorts(assignments) {
  const devices = boards.map((board) => assignments[board]);
  const duplicates = new Set(devices.filter((device, index) => device && devices.indexOf(device) !== index));
  for (const board of boards) {
    const select = portSelects[board];
    if (duplicates.has(assignments[board])) select.setAttribute("aria-invalid", "true");
    else select.removeAttribute("aria-invalid");
  }
  portError.textContent = duplicates.size ? "같은 USB 포트를 두 보드에 배정할 수 없습니다." : "";
  return duplicates.size === 0;
}

function setPortsBusy(busy) {
  portsBusy = busy;
  rescanPorts.disabled = busy;
  updateLedControls();
  for (const select of Object.values(portSelects)) select.disabled = busy || savedAssignments === null;
}

function updatePortDraft() {
  const assignments = readAssignments();
  validatePorts(assignments);
  portStatus.textContent = boards.some((board) => assignments[board] !== savedAssignments[board])
    ? "저장하지 않은 변경사항이 있습니다."
    : "";
}

async function scanPorts() {
  if (!arduinoEnabled() || !pageActive || portsBusy) return;
  const generation = pageGeneration;
  const draft = savedAssignments ? readAssignments() : null;
  setPortsBusy(true);
  portError.textContent = "";
  portStatus.textContent = "USB 포트를 검색하는 중입니다.";
  try {
    const config = await requestJSON(portsApi);
    if (generation !== pageGeneration) return;
    applyPorts(config, draft);
    updatePortDraft();
    if (!portStatus.textContent) {
      portStatus.textContent = config.ports.length
        ? `사용 가능한 USB 포트 ${config.ports.length}개를 찾았습니다.`
        : "연결된 USB 포트가 없습니다.";
    }
  } catch (error) {
    if (generation !== pageGeneration) return;
    portStatus.textContent = "";
    portError.textContent = messageFor(error, "USB 포트를 불러오지 못했습니다. 다시 검색해 주세요.");
  } finally {
    if (generation === pageGeneration) {
      setPortsBusy(false);
      void refreshLed();
    }
  }
}

portSettings.addEventListener("toggle", () => {
  if (!arduinoEnabled() || !portSettings.open) return;
  if (!savedAssignments) void scanPorts();
  void refreshLed();
});
rescanPorts.addEventListener("click", scanPorts);
for (const select of Object.values(portSelects)) select.addEventListener("change", updatePortDraft);
$("arduino-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!arduinoEnabled() || savePorts.disabled) return;
  const assignments = readAssignments();
  if (!validatePorts(assignments)) return;
  const generation = pageGeneration;
  invalidateLedRefresh();
  setPortsBusy(true);
  portStatus.textContent = "USB 포트 배정을 저장하는 중입니다.";
  try {
    const config = await requestJSON(portsApi, "PUT", { assignments });
    if (generation !== pageGeneration) return;
    applyPorts(config);
    portStatus.textContent = "이 노트북에 포트 배정을 저장했습니다. 아래에서 보드 연결 상태를 확인해 주세요.";
  } catch (error) {
    if (generation !== pageGeneration) return;
    portStatus.textContent = "";
    portError.textContent = messageFor(error, "USB 포트 배정을 저장하지 못했습니다. 다시 시도해 주세요.");
  } finally {
    if (generation === pageGeneration) {
      setPortsBusy(false);
      void refreshLed();
    }
  }
});

void loadCatalog();
