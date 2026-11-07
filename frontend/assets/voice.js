/**
 * Voice input.
 *
 * Records from the microphone, shows a waveform driven by the actual audio, and hands
 * the recording to /v1/transcribe. The audio is held in memory, sent once, and dropped —
 * it is never written to storage.
 *
 * Every failure here is spoken in plain words, because the people using this range from
 * students to CEOs and none of them should have to read a MediaRecorder error code.
 */

const PREFERRED = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/mp4",
];

export function voiceSupported() {
  return typeof navigator !== "undefined"
    && !!navigator.mediaDevices?.getUserMedia
    && typeof window.MediaRecorder !== "undefined";
}

function pickType() {
  return PREFERRED.find((t) => window.MediaRecorder?.isTypeSupported?.(t)) ?? "";
}

/**
 * Draw the microphone's own waveform. Real signal, not an animation on a timer.
 * Returns a stop function.
 */
function drawWave(canvas, analyser) {
  const ctx = canvas.getContext("2d");
  const data = new Uint8Array(analyser.frequencyBinCount);
  let raf = 0;
  let phase = 0;

  const frame = () => {
    raf = requestAnimationFrame(frame);
    analyser.getByteTimeDomainData(data);

    const { width, height } = canvas;
    ctx.clearRect(0, 0, width, height);

    // A rolling trace, so a pause is visibly a pause.
    ctx.beginPath();
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.strokeStyle = getComputedStyle(document.documentElement)
      .getPropertyValue("--ink")?.trim() || "#1a1a1a";

    const step = width / data.length;
    for (let i = 0; i < data.length; i += 1) {
      const y = height / 2 + ((data[i] - 128) / 128) * (height / 2.6);
      if (i === 0) ctx.moveTo(0, y);
      else ctx.lineTo(i * step, y);
    }
    ctx.stroke();

    // A soft pulse underneath, so silence still reads as "alive and waiting".
    phase += 0.06;
    ctx.beginPath();
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.22;
    for (let x = 0; x <= width; x += 3) {
      const y = height / 2
        + Math.sin(x / 34 + phase) * 4
        + Math.sin(x / 11 - phase) * 2;
      if (x === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
    ctx.globalAlpha = 1;
  };
  frame();
  return () => cancelAnimationFrame(raf);
}

/**
 * Record until stopped, then return {blob, mimeType}.
 * `onLevel` receives 0..1 so the caller can react to the voice.
 */
export async function record({ canvas, onLevel } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });

  const mimeType = pickType();
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  const chunks = [];
  recorder.addEventListener("dataavailable", (event) => {
    if (event.data?.size) chunks.push(event.data);
  });

  let stopWave = () => {};
  let audioCtx;
  if (canvas) {
    try {
      audioCtx = new (window.AudioContext ?? window.webkitAudioContext)();
      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      stopWave = drawWave(canvas, analyser);

      if (onLevel) {
        const levelData = new Uint8Array(analyser.frequencyBinCount);
        const tick = setInterval(() => {
          analyser.getByteTimeDomainData(levelData);
          let peak = 0;
          for (const v of levelData) peak = Math.max(peak, Math.abs(v - 128) / 128);
          onLevel(peak);
        }, 90);
        const clear = stopWave;
        stopWave = () => { clearInterval(tick); clear(); };
      }
    } catch { /* the waveform is a nicety; recording still works */ }
  }

  recorder.start();

  const finished = new Promise((resolve) => {
    recorder.addEventListener("stop", () => resolve());
  });

  return {
    async stop() {
      if (recorder.state !== "inactive") recorder.stop();
      await finished;
      stopWave();
      audioCtx?.close?.();
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
      return { blob, mimeType: recorder.mimeType || "audio/webm" };
    },
  };
}


/* ============================================================
   Live speech to text.

   The browser's own recogniser fires interim results as it hears
   you, so the words land in the composer while you are still
   talking. It is faster than a round trip and needs no key.

   Note on privacy: in Chrome this path sends audio to the
   browser vendor's speech service, not to us. The fallback path
   sends it to Sarvam. Neither is stored by Salaar.
   ============================================================ */

const Recognition = typeof window !== "undefined"
  ? (window.SpeechRecognition ?? window.webkitSpeechRecognition)
  : undefined;

export function liveSupported() {
  return !!Recognition;
}

/**
 * Listen continuously and report text as it arrives.
 *
 *   onInterim(text) — a guess, still being revised
 *   onFinal(text)   — settled, safe to keep
 *   onError(message)— a sentence fit to show a person
 */
export function listenLive({ language = "en-IN", onInterim, onFinal, onError } = {}) {
  if (!Recognition) throw new Error("This browser cannot listen live.");

  const recognition = new Recognition();
  recognition.lang = language;
  recognition.continuous = true;
  recognition.interimResults = true;   // this is what makes it live
  recognition.maxAlternatives = 1;

  let stopped = false;

  recognition.addEventListener("result", (event) => {
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const result = event.results[i];
      const text = result[0]?.transcript ?? "";
      if (result.isFinal) onFinal?.(text.trim());
      else interim += text;
    }
    if (interim) onInterim?.(interim);
  });

  recognition.addEventListener("error", (event) => {
    const reason = event.error;
    if (reason === "no-speech") return;               // silence is not a failure
    if (reason === "aborted") return;                 // we stopped it ourselves
    onError?.(reason === "not-allowed" || reason === "service-not-allowed"
      ? "Your browser is blocking the microphone. Allow it for this site, then try again."
      : "Live listening stopped. You can type instead, or try again.");
  });

  // Chrome ends the session on a pause. Restart it, unless we were asked to stop.
  recognition.addEventListener("end", () => {
    if (!stopped) { try { recognition.start(); } catch { /* already restarting */ } }
  });

  recognition.start();

  return {
    stop() {
      stopped = true;
      try { recognition.stop(); } catch { /* already stopped */ }
    },
  };
}
