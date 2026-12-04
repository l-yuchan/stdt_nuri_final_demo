"use strict";

const demoCamera = (() => {
  const dialog = document.getElementById("camera-dialog");
  const preview = document.getElementById("camera-preview");
  const scanStatus = document.getElementById("camera-scan-status");
  const media = navigator.mediaDevices;
  let activeScan = null;

  function requireCamera() {
    if (!window.isSecureContext) {
      throw new Error("웹캠은 localhost 또는 HTTPS에서만 사용할 수 있습니다. Shift+F4로 QR 이미지를 열어 주세요.");
    }
    if (!media?.getUserMedia) {
      throw new Error("카메라를 사용할 수 없습니다. Shift+F4로 QR 이미지를 열어 주세요.");
    }
  }

  function cameraMessage(error) {
    switch (error.name) {
      case "NotAllowedError":
      case "SecurityError":
        return "브라우저 설정에서 카메라 권한을 허용하거나 Shift+F4로 QR 이미지를 열어 주세요.";
      case "NotFoundError":
      case "OverconstrainedError":
        return "카메라 연결과 운영자 설정을 확인하거나 Shift+F4로 QR 이미지를 열어 주세요.";
      case "NotReadableError":
      case "AbortError":
        return "다른 앱에서 카메라를 닫고 다시 시도해 주세요.";
      default:
        return "카메라를 열 수 없습니다. Shift+F4로 QR 이미지를 열어 주세요.";
    }
  }

  function stopTracks(stream) {
    stream?.getTracks().forEach((track) => track.stop());
  }

  async function startScan(scan) {
    try {
      const video = { width: { ideal: 1280 }, height: { ideal: 720 } };
      const selected = demoCameraPreference.get();
      if (selected) video.deviceId = { exact: selected };
      const stream = await media.getUserMedia({ video });
      if (activeScan !== scan) {
        stopTracks(stream);
        return;
      }
      preview.srcObject = stream;
      for (const track of stream.getVideoTracks()) {
        track.addEventListener("ended", () => scan.finish(null, new Error("카메라 연결을 확인해 주세요.")), { once: true });
      }
      await preview.play();
      if (activeScan !== scan) return;

      const decode = createDemoQrReader(960, true);
      let lastFrame = -1;
      scanStatus.textContent = "티켓의 QR 코드를 비춰 주세요.";
      scan.timer = setInterval(() => {
        if (preview.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || preview.currentTime === lastFrame) return;
        lastFrame = preview.currentTime;
        try {
          const code = decode(preview, preview.videoWidth, preview.videoHeight);
          if (code === undefined) return;
          if (isDemoTicketCode(code)) scan.finish(code);
          else scanStatus.textContent = "누리 가이드 티켓의 QR 코드를 비춰 주세요.";
        } catch {
          scan.finish(null, new Error("QR을 읽지 못했습니다. Shift+F4로 QR 이미지를 열어 주세요."));
        }
      }, 150);
    } catch (error) {
      scan.finish(null, new Error(cameraMessage(error)));
    }
  }

  function read() {
    requireCamera();
    dialog.showModal();
    scanStatus.textContent = "카메라 권한 요청이 표시되면 허용해 주세요.";
    return new Promise((resolve, reject) => {
      const scan = {
        timer: null,
        finish(code, error) {
          if (activeScan !== scan) return;
          activeScan = null;
          clearInterval(scan.timer);
          stopTracks(preview.srcObject);
          preview.srcObject = null;
          dialog.close();
          if (error) reject(error);
          else resolve(code);
        },
      };
      activeScan = scan;
      void startScan(scan);
    });
  }

  function stop() {
    activeScan?.finish(null);
  }

  document.getElementById("cancel-camera").addEventListener("click", stop);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    stop();
  });
  return { read, stop };
})();
