"use strict";

const $ = (id) => document.getElementById(id);
const settingsApi = "/api/admin/settings";
const queuesApi = "/api/admin/print-queues";
const portsApi = "/api/demo/arduino-ports";
const ledApi = "/api/admin/led";

async function request(url, method = "GET", body) {
  const options = { method, cache: "no-store" };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : "");
  }
  return response.json();
}

function status(target, message, error = false) {
  target.textContent = message;
  target.classList.toggle("error", error);
}

const fieldset = $("device-fields");
const restartStatus = $("restart-status");
const saveStatus = $("save-status");
const queueSelect = $("print-queue");
const rescanQueues = $("rescan-queues");
let printerQueues = [];

function renderQueueOptions(selected) {
  queueSelect.replaceChildren(new Option("실물 인쇄 안 함 (PDF만 사용)", ""));
  for (const name of printerQueues) queueSelect.add(new Option(name, name));
  if (selected && !printerQueues.includes(selected)) {
    queueSelect.add(new Option(`${selected} · 목록에서 확인되지 않음`, selected));
  }
  queueSelect.value = selected;
}

async function scanQueues() {
  const queueStatus = $("queue-status");
  rescanQueues.disabled = true;
  status(queueStatus, "프린터 목록을 불러오는 중입니다.");
  try {
    const { available, queues } = await request(queuesApi);
    printerQueues = queues;
    renderQueueOptions(queueSelect.value);
    status(queueStatus, !available ? "실물 인쇄는 Windows에서만 가능합니다."
      : queues.length ? `등록된 프린터 대기열 ${queues.length}개를 찾았습니다.`
        : "등록된 Windows 프린터 대기열이 없습니다.");
  } catch (error) {
    status(queueStatus, error.message || "프린터 목록을 불러오지 못했습니다.", true);
  } finally {
    rescanQueues.disabled = false;
  }
}

function renderSettings({ active, saved, restart_required, led_wiring, led_protocol }) {
  $("led-backend").value = saved.led.backend;
  $("led-wiring").textContent = led_wiring;
  $("arduino-wiring-help").textContent = led_protocol === "nano18"
    ? "A: 지하 1층 · B: 1층 · C: 2층 · D: 3층 보드입니다. Nano18 응답에는 층 정보가 없으므로 D2 시험으로 실제 배정을 확인해 주세요."
    : "v2 펌웨어 응답에서 보드 슬롯을 확인합니다.";
  $("mic-backend").value = saved.audio.mic_backend;
  $("mic-input").value = saved.audio.input_device ?? "";
  $("transcriber").value = saved.audio.transcriber;
  $("whisper-model").value = saved.audio.whisper_model;
  $("voice-language").value = saved.audio.language;
  $("voice-rate").value = saved.audio.sample_rate;
  $("voice-seconds").value = saved.audio.max_seconds;
  renderQueueOptions(saved.printing.queue);

  restartStatus.dataset.pending = String(restart_required);
  status(restartStatus, restart_required
    ? "저장한 설정이 아직 적용되지 않았습니다. 키오스크 서버를 다시 시작하면 적용됩니다."
    : "저장된 값과 현재 적용 중인 값이 같습니다.");
  const { led, audio, printing } = active;
  const values = [
    ["LED 모드", led.backend === "arduino" ? "Arduino 보드 사용" : "실제 LED 제어 안 함"],
    ["LED 펌웨어", led_protocol === "nano18" ? "Nano18" : "4보드 v2"],
    ["마이크", audio.mic_backend === "sounddevice" ? "사용 (sounddevice)" : "사용 안 함"],
    ["마이크 이름 또는 번호", audio.input_device ?? "자동 선택"],
    ["음성 인식 방식", audio.transcriber === "none" ? "사용 안 함"
      : audio.transcriber === "faster_whisper" ? "faster-whisper" : "로컬 Whisper CLI"],
    ["Whisper 모델", audio.whisper_model],
    ["언어 코드", audio.language],
    ["샘플링 속도", `${audio.sample_rate} Hz`],
    ["최대 녹음 시간", `${audio.max_seconds}초`],
    ["Windows 프린터 대기열", printing.queue || "실물 인쇄 안 함 (PDF만 사용)"],
  ];
  $("active-settings").replaceChildren(...values.map(([name, value]) => {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = name;
    description.textContent = value;
    row.append(term, description);
    return row;
  }));
  $("active-details").hidden = false;
  configureArduino(led.backend === "arduino");
}

function settingsDraft() {
  const microphone = $("mic-input").value.trim();
  return {
    led: { backend: $("led-backend").value },
    audio: {
      mic_backend: $("mic-backend").value,
      input_device: /^\d+$/.test(microphone) && Number.isSafeInteger(Number(microphone))
        ? Number(microphone) : microphone || null,
      transcriber: $("transcriber").value,
      whisper_model: $("whisper-model").value.trim(),
      language: $("voice-language").value,
      sample_rate: $("voice-rate").valueAsNumber,
      max_seconds: $("voice-seconds").valueAsNumber,
    },
    printing: { queue: queueSelect.value },
  };
}

rescanQueues.addEventListener("click", scanQueues);
$("device-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (fieldset.disabled) return;
  const draft = settingsDraft();
  fieldset.disabled = true;
  status(saveStatus, "장치 설정을 저장하는 중입니다.");
  try {
    renderSettings(await request(settingsApi, "PUT", draft));
    status(saveStatus, "이 실행 환경에 장치 설정을 저장했습니다.");
  } catch (error) {
    status(saveStatus, error.message || "장치 설정을 저장하지 못했습니다.", true);
  } finally {
    fieldset.disabled = false;
  }
});

async function loadSettings() {
  try {
    renderSettings(await request(settingsApi));
    fieldset.disabled = false;
    void scanQueues();
  } catch (error) {
    status(restartStatus, error.message || "장치 설정을 불러오지 못했습니다. 페이지를 새로고침해 주세요.", true);
    status($("arduino-status"), "현재 LED 모드를 확인하지 못했습니다.", true);
  }
}

const cameraSelect = $("camera-device");
const rescanCameras = $("rescan-cameras");
const cameraStatus = $("camera-status");
const media = navigator.mediaDevices;
const hasCameraAccess = window.isSecureContext && media?.getUserMedia && media.enumerateDevices;
let cameraScan = null;

function cameraError(error) {
  if (["NotAllowedError", "SecurityError"].includes(error.name)) {
    return "카메라 권한이 없습니다. 브라우저의 사이트 설정에서 카메라를 허용해 주세요.";
  }
  if (error.name === "NotFoundError") return "연결된 카메라가 없습니다.";
  return "카메라를 열지 못했습니다. 연결과 다른 앱의 카메라 사용 여부를 확인해 주세요.";
}

async function scanCameras(requestAccess = false) {
  if (!hasCameraAccess) {
    status(cameraStatus, "이 브라우저에서 웹캠을 사용할 수 없습니다. localhost 또는 127.0.0.1로 접속해 주세요.", true);
    return;
  }
  if (cameraScan) return;
  const current = { stream: null };
  cameraScan = current;
  rescanCameras.disabled = cameraSelect.disabled = true;
  status(cameraStatus, requestAccess ? "카메라 권한과 연결을 확인하는 중입니다." : "카메라 목록을 불러오는 중입니다.");
  try {
    if (requestAccess) {
      const stream = await media.getUserMedia({ video: true, audio: false });
      if (cameraScan !== current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      current.stream = stream;
    }
    const cameras = (await media.enumerateDevices()).filter(({ kind }) => kind === "videoinput");
    if (cameraScan !== current) return;
    const selected = demoCameraPreference.get();
    cameraSelect.replaceChildren(new Option("브라우저 기본 카메라", ""));
    for (const [index, { deviceId, label }] of cameras.entries()) {
      if (deviceId) cameraSelect.add(new Option(label || `카메라 ${index + 1}`, deviceId));
    }
    if (selected && !cameras.some(({ deviceId }) => deviceId === selected)) {
      cameraSelect.add(new Option("저장된 카메라 · 연결 또는 권한 확인 필요", selected));
    }
    cameraSelect.value = selected;
    status(cameraStatus, !cameras.length ? "연결된 카메라가 없습니다."
      : cameras.some(({ deviceId, label }) => !deviceId || !label)
        ? "카메라 검색을 누르고 권한을 허용하면 장치 이름을 확인할 수 있습니다."
        : "카메라를 선택하면 바로 저장됩니다.");
  } catch (error) {
    if (cameraScan === current) status(cameraStatus, cameraError(error), true);
  } finally {
    if (cameraScan === current) {
      current.stream?.getTracks().forEach((track) => track.stop());
      cameraScan = null;
      rescanCameras.disabled = cameraSelect.disabled = false;
    }
  }
}

rescanCameras.addEventListener("click", () => void scanCameras(true));
cameraSelect.addEventListener("change", () => {
  const saved = demoCameraPreference.set(cameraSelect.value);
  status(cameraStatus, saved ? "이 브라우저에 QR 카메라 설정을 저장했습니다."
    : "브라우저 저장소에 접근할 수 없습니다. 사이트 설정을 확인해 주세요.", !saved);
});
media?.addEventListener("devicechange", () => void scanCameras());
window.addEventListener("pagehide", () => {
  cameraScan?.stream?.getTracks().forEach((track) => track.stop());
  cameraScan = null;
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) void scanCameras();
});

const boards = ["A", "B", "C", "D"];
const portSelects = Object.fromEntries(boards.map((slot) => [slot, $(`port-${slot.toLowerCase()}`)]));
const portStatus = $("port-status");
const rescanPorts = $("rescan-ports");
const savePorts = $("save-ports");
const ledStatus = $("led-status");
const reconnect = $("reconnect-led");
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
  const state = document.createElement("p");
  const message = document.createElement("p");
  const identify = document.createElement("button");
  heading.textContent = `보드 ${slot}`;
  identify.type = "button";
  identify.textContent = "D2 시험";
  identify.setAttribute("aria-label", `보드 ${slot} D2 LED 시험`);
  identify.disabled = true;
  identify.addEventListener("click", () => void operateLed(slot));
  card.append(heading, state, message, identify);
  $("led-boards").append(card);
  return [slot, { card, state, message, identify }];
}));
let arduinoActive = false;
let portsBusy = false;
let savedAssignments = null;
let ledSnapshot = null;
let ledBusy = false;
let ledReading = false;
let ledRevision = 0;

function configureArduino(active) {
  $("arduino-controls").hidden = !active;
  status($("arduino-status"), active ? "현재 Arduino 보드를 사용 중입니다."
    : "현재 실제 LED를 제어하지 않습니다. 먼저 LED 모드를 Arduino로 저장한 뒤 키오스크 서버를 다시 시작해 주세요.");
  if (active && !arduinoActive) {
    arduinoActive = true;
    void scanPorts();
    setInterval(refreshLed, 3000);
  }
}

function readAssignments() {
  return Object.fromEntries(boards.map((slot) => [slot, portSelects[slot].value || null]));
}

function renderPorts({ assignments, ports }, draft) {
  const connected = new Set(ports.map(({ device }) => device));
  for (const slot of boards) {
    const select = portSelects[slot];
    const saved = assignments[slot];
    const chosen = draft && draft[slot] !== savedAssignments[slot] ? draft[slot] : saved;
    select.replaceChildren(new Option("배정 안 함", ""));
    for (const { device, description } of ports) {
      select.add(new Option(description === device ? device : `${device} · ${description}`, device));
    }
    if (saved && !connected.has(saved)) select.add(new Option(`${saved} · 연결 안 됨 (저장됨)`, saved));
    if (chosen && chosen !== saved && !connected.has(chosen)) {
      select.add(new Option(`${chosen} · 연결 안 됨 (미저장)`, chosen));
    }
    select.value = chosen ?? "";
  }
  savedAssignments = assignments;
}

function portKey(port) {
  return /^com\d+$/i.test(port) ? port.toUpperCase() : port;
}

function updateBoardControls() {
  const blocked = portsBusy || ledBusy;
  const draft = readAssignments();
  const chosen = Object.values(draft).filter(Boolean).map(portKey);
  const duplicates = new Set(chosen.filter((port, index) => chosen.indexOf(port) !== index));
  const changed = savedAssignments && boards.some((slot) => draft[slot] !== savedAssignments[slot]);
  rescanPorts.disabled = blocked;
  savePorts.disabled = blocked || !changed || duplicates.size > 0;
  reconnect.disabled = blocked;
  for (const slot of boards) {
    const select = portSelects[slot];
    select.disabled = blocked || savedAssignments === null;
    if (draft[slot] && duplicates.has(portKey(draft[slot]))) select.setAttribute("aria-invalid", "true");
    else select.removeAttribute("aria-invalid");
    diagnostics[slot].identify.disabled = blocked || ledSnapshot?.backend !== "arduino"
      || ledSnapshot.boards[slot]?.state !== "ready";
  }
  return { changed, duplicate: duplicates.size > 0 };
}

function announcePorts(unchanged = "") {
  const { changed, duplicate } = updateBoardControls();
  status(portStatus, duplicate ? "같은 USB 포트를 두 보드에 배정할 수 없습니다."
    : changed ? "저장하지 않은 포트 배정이 있습니다." : unchanged, duplicate);
}

async function scanPorts() {
  if (portsBusy || ledBusy) return;
  const draft = savedAssignments ? readAssignments() : null;
  portsBusy = true;
  updateBoardControls();
  status(portStatus, "USB 포트를 검색하는 중입니다.");
  try {
    const config = await request(portsApi);
    renderPorts(config, draft);
    announcePorts(config.ports.length ? `사용 가능한 USB 포트 ${config.ports.length}개를 찾았습니다.`
      : "연결된 USB 포트가 없습니다.");
  } catch (error) {
    status(portStatus, error.message || "USB 포트 목록을 불러오지 못했습니다.", true);
  } finally {
    portsBusy = false;
    updateBoardControls();
    void refreshLed();
  }
}

function renderLed(snapshot) {
  ledSnapshot = snapshot;
  for (const slot of boards) {
    const { card, state, message } = diagnostics[slot];
    const board = snapshot?.boards[slot];
    card.dataset.state = board?.state ?? "unknown";
    state.textContent = `${boardLabels.get(board?.state) ?? "연결 상태 확인 안 됨"}${board?.port ? ` · ${board.port}` : ""}`;
    message.textContent = board?.message ?? "";
  }
  updateBoardControls();
}

async function refreshLed() {
  if (!arduinoActive || document.hidden || ledReading || portsBusy || ledBusy) return;
  const revision = ledRevision;
  ledReading = true;
  try {
    const snapshot = await request(ledApi);
    if (revision === ledRevision) renderLed(snapshot);
  } catch {
    if (revision === ledRevision) renderLed(null);
  } finally {
    ledReading = false;
  }
}

async function operateLed(slot) {
  if ((slot ? diagnostics[slot].identify : reconnect).disabled) return;
  ledRevision += 1;
  ledBusy = true;
  updateBoardControls();
  status(ledStatus, slot ? `보드 ${slot}의 D2 LED를 시험하는 중입니다.` : "LED 보드 연결을 다시 확인하는 중입니다.");
  try {
    const snapshot = await request(`${ledApi}/${slot ? `identify/${slot}` : "reconnect"}`, "POST");
    renderLed(snapshot);
    if (slot) {
      const ready = snapshot.boards[slot]?.state === "ready";
      status(ledStatus, ready ? `보드 ${slot}의 D2 시험 명령을 확인했습니다. 실제로 켜졌는지 보드에서 확인해 주세요.`
        : `보드 ${slot}의 D2 시험 완료를 확인하지 못했습니다.`, !ready);
    } else {
      const ready = boards.filter((board) => snapshot.boards[board]?.state === "ready").length;
      status(ledStatus, `연결이 확인된 보드: ${ready}/${boards.length}. 보드별 상태를 확인해 주세요.`);
    }
  } catch (error) {
    renderLed(null);
    status(ledStatus, error.message || "LED 보드 명령을 완료하지 못했습니다. USB 연결을 확인해 주세요.", true);
  } finally {
    ledBusy = false;
    updateBoardControls();
    void refreshLed();
  }
}

rescanPorts.addEventListener("click", scanPorts);
reconnect.addEventListener("click", () => void operateLed());
for (const select of Object.values(portSelects)) select.addEventListener("change", () => announcePorts());
document.addEventListener("visibilitychange", refreshLed);
$("arduino-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (savePorts.disabled) return;
  const assignments = readAssignments();
  ledRevision += 1;
  portsBusy = true;
  updateBoardControls();
  status(portStatus, "USB 포트 배정을 저장하는 중입니다.");
  try {
    renderPorts(await request(portsApi, "PUT", { assignments }));
    status(portStatus, "USB 포트 배정을 저장했습니다. 보드별 연결 상태를 확인해 주세요.");
  } catch (error) {
    status(portStatus, error.message || "USB 포트 배정을 저장하지 못했습니다.", true);
  } finally {
    portsBusy = false;
    updateBoardControls();
    void refreshLed();
  }
});

void loadSettings();
void scanCameras();
