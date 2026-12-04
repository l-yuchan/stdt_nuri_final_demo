"use strict";

function isDemoTicketCode(code) {
  return code.length === 38 && /^NURI1:[A-Za-z0-9_-]{32}$/.test(code);
}

function createDemoQrReader(maxSide, video = false) {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { alpha: false, willReadFrequently: true });
  if (!context) throw new Error("이 브라우저에서는 QR 코드를 읽을 수 없습니다.");
  const options = { inversionAttempts: video ? "dontInvert" : "attemptBoth" };
  return (source, width, height) => {
    const scale = Math.min(1, maxSide / Math.max(width, height));
    const w = Math.max(1, Math.round(width * scale));
    const h = Math.max(1, Math.round(height * scale));
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    if (!video) {
      context.fillStyle = "white";
      context.fillRect(0, 0, w, h);
    }
    context.drawImage(source, 0, 0, w, h);
    const pixels = context.getImageData(0, 0, w, h);
    return jsQR(pixels.data, w, h, options)?.data;
  };
}

async function readDemoTicketImage(file) {
  if (!file || file.size === 0) {
    throw new Error("QR 코드가 담긴 이미지 파일을 선택해 주세요.");
  }
  if (file.size > 12 * 1024 * 1024) {
    throw new Error("이미지 파일이 너무 큽니다. 12MB 이하의 이미지를 선택해 주세요.");
  }

  const imageError = "이미지를 읽을 수 없습니다. PNG, JPEG 또는 WebP 파일을 선택해 주세요.";
  let header;
  try {
    header = new DataView(await file.slice(0, 12).arrayBuffer());
  } catch {
    throw new Error(imageError);
  }
  const png = header.byteLength >= 8
    && header.getUint32(0) === 0x89504e47 && header.getUint32(4) === 0x0d0a1a0a;
  const jpeg = header.byteLength >= 3
    && header.getUint16(0) === 0xffd8 && header.getUint8(2) === 0xff;
  const webp = header.byteLength >= 12
    && header.getUint32(0) === 0x52494646 && header.getUint32(8) === 0x57454250;
  if (!png && !jpeg && !webp) throw new Error(imageError);

  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error(imageError);
  }

  let code;
  try {
    const { width, height } = bitmap;
    if (Math.max(width, height) > 8192 || width * height > 24_000_000) {
      throw new Error("이미지 해상도가 너무 높습니다. QR 부분만 잘라 다시 선택해 주세요.");
    }

    try {
      code = createDemoQrReader(2048)(bitmap, width, height);
    } catch {
      throw new Error(imageError);
    }
  } finally {
    bitmap.close();
  }

  if (code === undefined) {
    throw new Error("QR 코드를 찾지 못했습니다. QR 전체와 흰 여백이 보이도록 다시 캡처해 주세요.");
  }
  if (!isDemoTicketCode(code)) {
    throw new Error("누리 가이드 영수증 QR 코드가 아닙니다.");
  }
  return code;
}
