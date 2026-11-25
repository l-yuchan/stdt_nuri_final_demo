const AREA_COLORS = {
  사회관계: "#f08a72",
  "신체운동·건강": "#86c47f",
  예술경험: "#f5b544",
  의사소통: "#7fb4e8",
  자연탐구: "#b9a0e8",
};

const state = {
  catalog: null,
  recording: false,
  busy: false,
  speak: true,
  last: null,
};

const els = {
  status: document.getElementById("status"),
  map: document.getElementById("map"),
  idle: document.getElementById("idle"),
  result: document.getElementById("result"),
  typeName: document.getElementById("type-name"),
  typeAreas: document.getElementById("type-areas"),
  transcript: document.getElementById("transcript"),
  bars: document.getElementById("bars"),
  recommend: document.getElementById("recommend"),
  evidence: document.getElementById("evidence"),
  talk: document.getElementById("talk"),
  talkLabel: document.getElementById("talk-label"),
  form: document.getElementById("text-form"),
  input: document.getElementById("text-input"),
  banner: document.getElementById("banner"),
  mute: document.getElementById("mute"),
  sessionNote: document.getElementById("session-note"),
  mapNote: document.getElementById("map-note"),
};

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    node.setAttribute(key, value);
  }
  return node;
}

function setStatus(text, live = false) {
  els.status.textContent = text;
  els.status.classList.toggle("live", live);
}

let bannerTimer = 0;

function showBanner(message, { sticky = true } = {}) {
  window.clearTimeout(bannerTimer);
  if (!message) {
    els.banner.hidden = true;
    return;
  }
  els.banner.textContent = message;
  els.banner.hidden = false;
  if (!sticky) {
    bannerTimer = window.setTimeout(() => {
      els.banner.hidden = true;
    }, 9000);
  }
}

function titleFor(id) {
  const found = state.catalog?.exhibits.find((item) => item.id === id);
  return found ? found.title : "";
}

function renderMap() {
  const layout = state.catalog.layout;
  const [, , width, height] = layout.viewBox;
  els.map.setAttribute("viewBox", layout.viewBox.join(" "));
  els.map.replaceChildren();

  els.map.appendChild(
    svg("rect", {
      x: 6,
      y: 6,
      width: width - 12,
      height: height - 12,
      rx: 26,
      fill: "#111821",
      stroke: "#293442",
      "stroke-width": 2,
    })
  );

  // 통로 느낌의 안내선: 전시 구역을 가로지르는 얇은 선
  for (const y of [220, 360, 500]) {
    els.map.appendChild(
      svg("line", {
        x1: 60,
        y1: y,
        x2: width - 60,
        y2: y,
        stroke: "#1d2733",
        "stroke-width": 2,
        "stroke-dasharray": "10 14",
      })
    );
  }

  for (const spot of layout.spots) {
    const group = svg("g", { class: "spot", "data-id": spot.id });
    const halo = svg("circle", {
      class: "halo",
      cx: spot.x,
      cy: spot.y,
      r: 24,
      "stroke-width": 2,
    });
    const body = svg("circle", {
      cx: spot.x,
      cy: spot.y,
      r: 24,
      fill: "#1d2733",
      stroke: "#33414f",
      "stroke-width": 2,
    });
    const label = svg("text", { x: spot.x, y: spot.y + 1 });
    label.textContent = String(spot.id);
    const tooltip = svg("title");
    tooltip.textContent = `${spot.id}. ${titleFor(spot.id)}`;
    group.append(body, halo, label, tooltip);
    els.map.appendChild(group);
  }
}

function markMap(primaryId, secondaryIds) {
  for (const group of els.map.querySelectorAll(".spot")) {
    group.classList.remove("primary", "secondary");
    const id = Number(group.dataset.id);
    const body = group.querySelector("circle:nth-of-type(1)");
    if (id === primaryId) {
      group.classList.add("primary");
      body.setAttribute("fill", "#f5b544");
      body.setAttribute("stroke", "#ffd98a");
    } else if (secondaryIds.includes(id)) {
      group.classList.add("secondary");
      body.setAttribute("fill", "#184942");
      body.setAttribute("stroke", "#5fd0c5");
    } else {
      body.setAttribute("fill", "#1d2733");
      body.setAttribute("stroke", "#33414f");
    }
  }
}

function clearMap() {
  markMap(-1, []);
}

function renderBars(areas) {
  els.bars.replaceChildren();
  for (const area of areas) {
    const item = document.createElement("li");
    item.className = "bar";
    const name = document.createElement("span");
    name.textContent = area.area;
    const track = document.createElement("span");
    track.className = "bar-track";
    const fill = document.createElement("span");
    fill.className = "bar-fill";
    fill.style.width = `${Math.max(2, area.probability * 100)}%`;
    fill.style.background = AREA_COLORS[area.area] || "#5fd0c5";
    track.appendChild(fill);
    const value = document.createElement("span");
    value.className = "bar-value";
    value.textContent = `${Math.round(area.probability * 100)}%`;
    item.append(name, track, value);
    els.bars.appendChild(item);
  }
}

function renderRecommendation(rec, personality) {
  els.recommend.replaceChildren();
  const primary = document.createElement("div");
  primary.className = "recommend-primary";
  const pin = document.createElement("p");
  pin.className = "pin";
  pin.textContent = `지도 ${rec.primary.id}번 · ${rec.primary.area}`;
  const title = document.createElement("h3");
  title.textContent = `${rec.primary.id}. ${rec.primary.title}`;
  const blurb = document.createElement("p");
  blurb.textContent = rec.primary.blurb;
  primary.append(pin, title, blurb);
  els.recommend.appendChild(primary);

  if (rec.secondary.length) {
    const list = document.createElement("div");
    list.className = "recommend-list";
    for (const item of rec.secondary) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = `${item.id}. ${item.title}`;
      list.appendChild(chip);
    }
    els.recommend.appendChild(list);
  }

  const reason = document.createElement("p");
  reason.className = "reason";
  reason.textContent = personality.reason;
  els.recommend.appendChild(reason);
}

function renderEvidence(evidence) {
  els.evidence.replaceChildren();
  const seen = new Set();
  for (const link of evidence) {
    if (seen.has(link.sentence)) continue;
    seen.add(link.sentence);
    const item = document.createElement("li");
    const sentence = document.createElement("p");
    sentence.className = "sentence";
    sentence.textContent = `“${link.sentence}”`;
    const detail = document.createElement("p");
    detail.className = "link";
    const area = document.createElement("b");
    area.textContent = link.area;
    detail.append(area, ` · ${link.definition} · 유사도 ${link.score.toFixed(2)}`);
    item.append(sentence, detail);
    els.evidence.appendChild(item);
    if (seen.size >= 3) break;
  }
  if (!seen.size) {
    const item = document.createElement("li");
    item.textContent = "이 설명에서 특정 지표를 가리키는 문장을 찾지 못했습니다.";
    els.evidence.appendChild(item);
  }
}

function renderResult(result) {
  state.last = result;
  els.idle.hidden = true;
  els.result.hidden = false;
  els.result.parentElement.scrollTop = 0;
  els.typeName.textContent = result.personality.name;
  els.typeAreas.textContent = `${result.personality.first_area} · ${result.personality.second_area}`;
  els.transcript.textContent = result.text;
  renderBars(result.scores.areas);
  renderRecommendation(result.recommendation, result.personality);
  renderEvidence(result.evidence);
  markMap(
    result.recommendation.primary.id,
    result.recommendation.secondary.map((item) => item.id)
  );
  els.sessionNote.textContent = `LED ${result.led.backend} · ${result.timings_ms.total_ms}ms`;
  showBanner("");
  if (result.notes.length) {
    els.mapNote.textContent = `도식 배치 · ${result.notes.join(" / ")}`;
  }
}

async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || `요청이 실패했습니다 (${response.status})`);
  }
  return payload;
}

async function analyze(text) {
  if (state.busy || !text.trim()) return;
  state.busy = true;
  setStatus("아이 이야기를 읽고 있어요", true);
  try {
    const result = await post("/api/analyze", { text, speak: state.speak });
    renderResult(result);
    setStatus("추천을 준비했어요");
  } catch (error) {
    showBanner(String(error.message || error));
    setStatus("다시 시도해 주세요");
  } finally {
    state.busy = false;
  }
}

function setRecordingUI(active) {
  state.recording = active;
  els.talk.classList.toggle("recording", active);
  els.talkLabel.textContent = active ? "듣고 있어요 · 눌러서 끝내기" : "말씀해 주세요";
  setStatus(active ? "듣는 중" : "준비됨", active);
}

async function toggleTalk() {
  if (state.busy) return;
  if (!state.recording) {
    try {
      await post("/api/listen/start");
      showBanner("");
      setRecordingUI(true);
    } catch (error) {
      showBanner(`${error.message} — 아래에 글로 적어 주세요.`);
      els.input.focus();
    }
    return;
  }
  setRecordingUI(false);
  state.busy = true;
  setStatus("목소리를 글로 옮기고 있어요", true);
  try {
    const result = await post(`/api/listen/stop?speak=${state.speak}`);
    renderResult(result);
    setStatus("추천을 준비했어요");
  } catch (error) {
    showBanner(String(error.message || error));
    setStatus("다시 시도해 주세요");
  } finally {
    state.busy = false;
  }
}

async function boot() {
  try {
    const catalog = await fetch("/api/catalog").then((response) => response.json());
    state.catalog = catalog;
    renderMap();
    clearMap();
    const notes = (catalog.notes || []).join(" / ");
    if (notes) {
      els.mapNote.textContent = `도식 배치 · ${notes}`;
    }
  } catch (error) {
    setStatus("카탈로그를 불러오지 못했습니다");
    showBanner(String(error));
  }
}

els.talk.addEventListener("click", toggleTalk);

els.mute.addEventListener("click", () => {
  state.speak = !state.speak;
  els.mute.setAttribute("aria-pressed", String(state.speak));
  els.mute.textContent = state.speak ? "소리 켜짐" : "소리 꺼짐";
});

els.form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = els.input.value.trim();
  if (text) {
    els.input.value = "";
    els.input.style.height = "auto";
    analyze(text);
  }
});

els.input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    els.form.requestSubmit();
  }
});

els.input.addEventListener("input", () => {
  els.input.style.height = "auto";
  els.input.style.height = `${Math.min(els.input.scrollHeight, 96)}px`;
});

boot();
