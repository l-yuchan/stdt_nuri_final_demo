"use strict";

async function startPresenceDetector() {
  const assets = new URL("./vendor/mediapipe/", self.location.href);
  const { FilesetResolver, ObjectDetector } = await import(new URL("vision_bundle.mjs", assets));
  const files = await FilesetResolver.forVisionTasks(new URL("wasm", assets).href);
  const detector = await ObjectDetector.createFromOptions(files, {
    baseOptions: { modelAssetPath: new URL("efficientdet_lite0.tflite", assets).href },
    runningMode: "VIDEO",
    categoryAllowlist: ["person"],
    scoreThreshold: 0.55,
  });
  self.onmessage = ({ data: { image, timestamp } }) => {
    try {
      const { detections } = detector.detectForVideo(image, timestamp);
      // Apparent size, not a distance measurement. A wide close-up also counts.
      const near = detections.some(({ boundingBox: box }) => box.height >= 0.42 * image.height
        || (box.height >= 0.30 * image.height && box.width >= 0.25 * image.width));
      self.postMessage({ near });
    } catch (error) {
      console.error("Presence detection failed", error);
      detector.close();
      self.postMessage({ failed: true });
    } finally {
      image.close();
    }
  };
  self.postMessage({ ready: true });
}

startPresenceDetector().catch((error) => {
  console.error("Presence detector could not start", error);
  self.postMessage({ failed: true });
});
