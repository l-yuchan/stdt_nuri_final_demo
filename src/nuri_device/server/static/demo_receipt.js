"use strict";

(() => {
  const sheet = document.getElementById("receipt-sheet");
  const button = document.getElementById("print-ticket");
  const status = document.getElementById("ticket-status");
  const prepareError = "PDF를 준비할 수 없습니다. 결과를 다시 열어 주세요.";
  let revision = 0;

  function image(className, source, alt) {
    const element = document.createElement("img");
    element.className = className;
    element.alt = alt;
    element.src = source;
    return element;
  }

  function activityList(activities) {
    const list = document.createElement("ol");
    list.className = "receipt-activities";
    for (const { title, floor } of activities) {
      const item = document.createElement("li");
      const row = document.createElement("div");
      row.className = "receipt-activity";
      const name = document.createElement("span");
      name.textContent = title;
      const level = document.createElement("span");
      level.className = "receipt-floor";
      level.textContent = floor < 0 ? `지하 ${-floor}층` : `${floor}층`;
      row.append(name, level);
      item.append(row);
      list.append(item);
    }
    return list;
  }

  async function setDemoReceipt(result) {
    const current = ++revision;
    button.disabled = true;
    sheet.hidden = true;
    sheet.replaceChildren();
    status.textContent = "";
    if (!result) return;

    const { character, recommendation, ticket } = result;
    if (!ticket) {
      status.textContent = "이 결과의 PDF 티켓이 없습니다. 새 면담 후 다시 시도해 주세요.";
      return;
    }
    const silhouette = character?.silhouette_url;
    const qrUrl = ticket.qr_image_url;
    const activities = recommendation?.activities;
    if (typeof silhouette !== "string" || !silhouette || typeof qrUrl !== "string" || !qrUrl
        || !Array.isArray(activities) || activities.length !== 5
        || activities.some((item) => typeof item?.title !== "string" || !item.title.trim()
          || !Number.isInteger(item.floor))) {
      status.textContent = prepareError;
      return;
    }

    const art = image("receipt-silhouette", silhouette, "");
    const qr = image("receipt-qr", qrUrl, "이 결과를 다시 보는 QR 코드");
    try {
      await Promise.all([art.decode(), qr.decode(), document.fonts.ready]);
    } catch {
      if (current === revision) status.textContent = prepareError;
      return;
    }
    if (current !== revision) return;

    sheet.append(art, qr, activityList(activities));
    sheet.hidden = false;
    if (sheet.scrollHeight > sheet.clientHeight || sheet.scrollWidth > sheet.clientWidth) {
      sheet.hidden = true;
      sheet.replaceChildren();
      status.textContent = "활동 이름이 길어 PDF 한 장에 담을 수 없습니다. 관리자에게 알려 주세요.";
      return;
    }
    button.disabled = false;
  }

  button.addEventListener("click", () => {
    if (!button.disabled) window.print();
  });
  window.setDemoReceipt = setDemoReceipt;
  setDemoReceipt(null);
})();
