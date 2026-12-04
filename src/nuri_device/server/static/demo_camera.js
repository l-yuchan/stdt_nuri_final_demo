"use strict";

const demoCamera = (() => {
  const preview = document.getElementById("camera-preview");
  const status = document.getElementById("camera-status");
  const retry = document.getElementById("camera-retry");
  const media = navigator.mediaDevices;
  const workerUrl = new URL("demo_presence_worker.js", document.currentScript.src);
  const scanInterval = 180;
  const presenceInterval = 360;
  const qrClearDelay = 1500;
  const absenceDelay = 2500;
  let callbacks = null;
  let capture = null;
  let selected = "";
  let worker = null;
  let workerState = "loading";
  let inFlight = null;
  let lastQr = -Infinity;
  let handledCode = null;
  let codeMissingSince = null;
  let greeted = false;
  let positiveFrames = 0;
  let absentSince = null;

  function showStatus(message, retryable = false) {
    status.textContent = message;
    retry.hidden = !retryable;
  }

  function streamingStatus() {
    if (capture?.timer == null) return;
    const text = "티켓의 QR을 카메라에 비추면 자동으로 읽습니다.";
    showStatus(workerState === "failed" ? `${text} 사람 감지는 사용할 수 없습니다.` : text);
  }

  function cameraMessage(error) {
    switch (error.name) {
      case "NotAllowedError":
      case "SecurityError":
        return "자동 QR 조회를 사용하려면 브라우저에서 카메라 권한을 허용해 주세요.";
      case "NotFoundError":
      case "OverconstrainedError":
        return "카메라 연결과 운영자 설정을 확인해 주세요.";
      case "NotReadableError":
      case "AbortError":
        return "다른 앱에서 카메라를 닫고 다시 시도해 주세요.";
      default:
        return "카메라를 열 수 없습니다. QR 이미지로 조회할 수 있습니다.";
    }
  }

  function stopTracks(stream) {
    stream?.getTracks().forEach((track) => track.stop());
  }

  function stopCapture() {
    if (!capture) return;
    clearInterval(capture.timer);
    capture = null;
    stopTracks(preview.srcObject);
    preview.srcObject = null;
    codeMissingSince = absentSince = null;
    positiveFrames = 0;
  }

  function acceptQr(code, now) {
    if (code) lastQr = now;
    if (handledCode !== null) {
      if (code === handledCode) codeMissingSince = null;
      else {
        codeMissingSince ??= now;
        if (now - codeMissingSince >= qrClearDelay) handledCode = null;
      }
    }
    if (code && code !== handledCode && callbacks.onTicket(code)) {
      handledCode = code;
      codeMissingSince = null;
    }
  }

  function acceptPresence(near, now) {
    if (!near) {
      positiveFrames = 0;
      absentSince ??= now;
      if (now - absentSince >= absenceDelay) greeted = false;
      return;
    }
    absentSince = null;
    positiveFrames = Math.min(2, positiveFrames + 1);
    // Prefer the ticket when a visitor approaches holding one.
    if (!greeted && positiveFrames === 2 && now - lastQr > qrClearDelay) {
      greeted = callbacks.onPresence();
    }
  }

  function presenceFailed() {
    worker?.terminate();
    worker = inFlight = null;
    workerState = "failed";
    streamingStatus();
  }

  function startWorker() {
    if (worker || workerState === "failed") return;
    try {
      const detector = new Worker(workerUrl);
      worker = detector;
      detector.onmessage = ({ data }) => {
        if (worker !== detector) return;
        if (data.failed) {
          presenceFailed();
        } else if (data.ready) {
          workerState = "ready";
        } else {
          const current = inFlight;
          inFlight = null;
          if (current === capture && current !== null) acceptPresence(data.near, performance.now());
        }
      };
      detector.onerror = () => { if (worker === detector) presenceFailed(); };
    } catch {
      presenceFailed();
    }
  }

  async function inspectPresence(current, now, width, height) {
    const detector = worker;
    inFlight = current;
    try {
      const scale = Math.min(1, 512 / Math.max(width, height));
      const image = await createImageBitmap(preview, {
        resizeWidth: Math.round(width * scale),
        resizeHeight: Math.round(height * scale),
      });
      if (capture !== current || worker !== detector) {
        image.close();
        if (worker === detector) inFlight = null;
        return;
      }
      try {
        detector.postMessage({ image, timestamp: now }, [image]);
      } catch (error) {
        image.close();
        throw error;
      }
    } catch {
      if (worker !== detector) return;
      if (capture === current) presenceFailed();
      else inFlight = null;
    }
  }

  async function connect() {
    if (!callbacks || capture || document.hidden) return;
    if (!window.isSecureContext || !media?.getUserMedia) {
      showStatus("카메라를 사용할 수 없습니다. QR 이미지로 조회할 수 있습니다.");
      return;
    }
    const current = { timer: null };
    capture = current;
    selected = demoCameraPreference.get();
    showStatus("카메라 권한 요청이 표시되면 허용해 주세요.");
    try {
      const video = { width: { ideal: 1280 }, height: { ideal: 720 } };
      if (selected) video.deviceId = { exact: selected };
      const stream = await media.getUserMedia({ video, audio: false });
      if (capture !== current) {
        stopTracks(stream);
        return;
      }
      preview.srcObject = stream;
      for (const track of stream.getVideoTracks()) {
        track.addEventListener("ended", () => {
          if (capture !== current) return;
          stopCapture();
          showStatus("카메라 연결이 끊겼습니다. 다시 연결해 주세요.", true);
        }, { once: true });
      }
      await preview.play();
      if (capture !== current) return;
      const decode = createDemoQrReader(960, true);
      let lastFrame = -1;
      let lastPresence = -Infinity;
      startWorker();
      current.timer = setInterval(() => {
        if (preview.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || preview.currentTime === lastFrame) return;
        lastFrame = preview.currentTime;
        const { videoWidth: width, videoHeight: height } = preview;
        const now = performance.now();
        let code;
        try {
          code = decode(preview, width, height);
        } catch {
          stopCapture();
          showStatus("카메라에서 QR을 읽지 못했습니다. 다시 연결해 주세요.", true);
          return;
        }
        acceptQr(code && isDemoTicketCode(code) ? code : null, now);
        if (workerState === "ready" && !inFlight && now - lastPresence >= presenceInterval) {
          lastPresence = now;
          void inspectPresence(current, now, width, height);
        }
      }, scanInterval);
      streamingStatus();
    } catch (error) {
      if (capture !== current) return;
      stopCapture();
      showStatus(cameraMessage(error), true);
    }
  }

  retry.addEventListener("click", () => void connect());
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopCapture();
    else void connect();
  });
  window.addEventListener("storage", () => {
    if (!callbacks || demoCameraPreference.get() === selected) return;
    stopCapture();
    void connect();
  });
  media?.addEventListener("devicechange", () => { if (!retry.hidden) void connect(); });

  return {
    start(handlers) {
      callbacks = handlers;
      void connect();
    },
    stop() {
      callbacks = null;
      stopCapture();
      worker?.terminate();
      worker = inFlight = null;
      workerState = "loading";
    },
  };
})();
