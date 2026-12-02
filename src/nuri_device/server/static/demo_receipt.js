"use strict";

(() => {
  const sheet = document.getElementById("receipt-sheet");
  const button = document.getElementById("print-ticket");
  const status = document.getElementById("ticket-status");
  let revision = 0;

  function text(tag, content) {
    const element = document.createElement(tag);
    element.textContent = content;
    return element;
  }

  function svg(tag, attributes) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    return element;
  }

  function buildMap(layout, orderById) {
    const [,, width, height] = layout.viewBox;
    const unit = Math.min(width, height) / 640;
    const map = svg("svg", {
      viewBox: layout.viewBox.join(" "),
      role: "img",
      "aria-label": `${layout.floor} 안내도: 번호는 추천 활동 순서입니다.`,
    });
    const markers = svg("g", {});
    for (const { id, x, y } of layout.spots) {
      const order = orderById.get(id);
      if (order === undefined) {
        map.append(svg("circle", {
          cx: x, cy: y, r: 13 * unit, fill: "none", stroke: "#686868", "stroke-width": 5 * unit,
        }));
        continue;
      }
      const label = svg("text", {
        x, y, fill: "#fff", "font-size": 51 * unit, "font-weight": 700,
        "text-anchor": "middle", "dominant-baseline": "central",
      });
      label.textContent = order;
      markers.append(svg("circle", { cx: x, cy: y, r: 42 * unit, fill: "#000" }), label);
    }
    map.append(markers);
    return map;
  }

  function setDemoReceipt(result) {
    const current = ++revision;
    button.disabled = true;
    sheet.hidden = true;
    sheet.replaceChildren();
    status.textContent = "";
    if (!result) return;

    const { character, recommendation, layout, ticket } = result;
    if (!ticket) {
      status.textContent = "결과가 보관되지 않아 영수증 PDF를 저장할 수 없습니다.";
      return;
    }

    const header = document.createElement("header");
    header.className = "receipt-header";
    header.append(text("p", "누리 가이드"), text("h1", "상상이 탐험 티켓"));

    const art = document.createElement("img");
    art.alt = `상상이 ${character.name}`;
    art.src = character.image_url;
    const characterCopy = document.createElement("div");
    characterCopy.append(text("p", "나의 상상이"), text("h2", character.name));
    const characterBlock = document.createElement("section");
    characterBlock.className = "receipt-character";
    characterBlock.append(art, characterCopy);

    const activities = document.createElement("section");
    const list = document.createElement("ol");
    const orderById = new Map();
    for (const { id, title } of [recommendation.primary, ...recommendation.secondary]) {
      orderById.set(id, orderById.size + 1);
      list.append(text("li", title));
    }
    activities.append(text("h2", "추천 활동"), list);
    if (recommendation.provisional) {
      activities.append(text("p", "추천 활동과 순서는 임시 기준입니다."));
    }

    const map = document.createElement("section");
    map.className = "receipt-map";
    map.append(text("h2", `${layout.floor} 안내도`), buildMap(layout, orderById));
    if (layout.provisional) {
      map.append(text("p", "임시 안내도이며 실제 위치와 다를 수 있습니다."));
    }

    const qr = document.createElement("img");
    qr.alt = "이 결과를 다시 보는 QR 코드";
    qr.src = ticket.qr_image_url;
    const replayCopy = document.createElement("div");
    replayCopy.append(
      text("h2", "QR 다시 보기"),
      text("p", "QR 전체가 보이게 사진을 찍거나 PDF 화면을 캡처하세요. 키오스크의 ‘QR 다시 보기’에서 그 이미지를 선택하세요."),
    );
    const replay = document.createElement("section");
    replay.className = "receipt-replay";
    replay.append(qr, replayCopy);

    sheet.append(header, characterBlock, activities, map, replay);
    status.textContent = "영수증을 준비하는 중입니다.";
    Promise.all([art.decode(), qr.decode()]).then(() => {
      if (current !== revision) return;
      sheet.hidden = false;
      button.disabled = false;
      status.textContent = "인쇄 대화상자에서 ‘PDF로 저장’을 선택해 주세요.";
    }, () => {
      if (current !== revision) return;
      sheet.replaceChildren();
      status.textContent = "영수증 이미지를 불러오지 못해 PDF를 저장할 수 없습니다.";
    });
  }

  button.addEventListener("click", () => {
    if (!button.disabled) window.print();
  });
  window.setDemoReceipt = setDemoReceipt;
  setDemoReceipt(null);
})();
