const statusBadge = document.getElementById("status-badge");
const subtitleOverlay = document.getElementById("subtitle-overlay");
const dubbingToggle = document.getElementById("dubbing-toggle");
const accentSelect = document.getElementById("accent-select");
const fontSizeRange = document.getElementById("font-size-range");
const downloadSrtBtn = document.getElementById("download-srt-btn");

const subtitleHistory = [];
const audioQueue = [];
let isPlayingAudio = false;
let socket = null;

function setStatus(online) {
  statusBadge.textContent = online ? "En directe" : "Desconnectat";
  statusBadge.className = `badge ${online ? "online" : "offline"}`;
}

function sendPreferences() {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  socket.send(
    JSON.stringify({
      type: "preferences",
      accent: accentSelect.value,
      dubbing: dubbingToggle.checked,
    })
  );
}

function playNextAudio() {
  if (isPlayingAudio || audioQueue.length === 0) return;
  isPlayingAudio = true;
  const { b64, format } = audioQueue.shift();
  const mime = format === "mp3" ? "audio/mpeg" : "audio/wav";
  const audio = new Audio(`data:${mime};base64,${b64}`);
  audio.onended = () => {
    isPlayingAudio = false;
    playNextAudio();
  };
  audio.onerror = () => {
    isPlayingAudio = false;
    playNextAudio();
  };
  audio.play().catch(() => {
    isPlayingAudio = false;
  });
}

function connectWebSocket() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${protocol}://${location.host}/ws`);

  socket.onopen = () => {
    setStatus(true);
    sendPreferences();
  };

  socket.onclose = () => {
    setStatus(false);
    setTimeout(connectWebSocket, 2000);
  };

  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "subtitle" && msg.text_ca) {
      subtitleOverlay.textContent = msg.text_ca;
      subtitleHistory.push({
        start: msg.start_ts ?? subtitleHistory.length * 3,
        end: msg.end_ts ?? (subtitleHistory.length + 1) * 3,
        text: msg.text_ca,
      });
      if (dubbingToggle.checked && msg.audio_b64) {
        audioQueue.push({
          b64: msg.audio_b64,
          format: msg.audio_format || "mp3",
        });
        playNextAudio();
      }
    }
  };
}

function formatSrtTime(seconds) {
  const totalMs = Math.max(0, Math.round(seconds * 1000));
  const ms = totalMs % 1000;
  const totalSec = Math.floor(totalMs / 1000);
  const sec = totalSec % 60;
  const min = Math.floor(totalSec / 60) % 60;
  const hr = Math.floor(totalSec / 3600);
  const pad = (n, len = 2) => String(n).padStart(len, "0");
  return `${pad(hr)}:${pad(min)}:${pad(sec)},${pad(ms, 3)}`;
}

function downloadSrt() {
  if (subtitleHistory.length === 0) return;
  const content = subtitleHistory
    .map(
      (item, idx) =>
        `${idx + 1}\n${formatSrtTime(item.start)} --> ${formatSrtTime(item.end)}\n${item.text}\n`
    )
    .join("\n");
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "samfaina-subtitols.srt";
  link.click();
  URL.revokeObjectURL(url);
}

dubbingToggle.addEventListener("change", sendPreferences);
accentSelect.addEventListener("change", sendPreferences);
fontSizeRange.addEventListener("input", () => {
  subtitleOverlay.style.fontSize = `${fontSizeRange.value}px`;
});
downloadSrtBtn.addEventListener("click", downloadSrt);

connectWebSocket();
