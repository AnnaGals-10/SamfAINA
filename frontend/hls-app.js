// Versió HLS: el vídeo i el doblatge arriben JUNTS dins el mateix flux (com a
// YouTube/Twitch), així que el reproductor del mòbil els manté sincronitzats.
// Els subtítols arriben pel WebSocket i es mostren quan el VÍDEO arriba a
// l'instant de la frase, fent servir el rellotge del flux (PROGRAM-DATE-TIME).

const video = document.getElementById("video-feed");
const statusBadge = document.getElementById("status-badge");
const subtitleOverlay = document.getElementById("subtitle-overlay");
const dubbingToggle = document.getElementById("dubbing-toggle");
const fontSizeRange = document.getElementById("font-size-range");
const downloadSrtBtn = document.getElementById("download-srt-btn");
const latencyLabel = document.getElementById("latency");
const SRC = "/hls/live.m3u8";

let hls = null;
let cfg = { video_delay_seconds: 8, sync_offset_seconds: 0.5, hls_pdt_skew: 0 };
const pending = [];          // subtítols esperant el seu moment al vídeo
const subtitleHistory = [];

// ---- Reproductor ----------------------------------------------------------------
function startPlayer() {
  if (window.Hls && Hls.isSupported()) {             // Android / Chrome / escriptori
    // ~3 s darrere del directe (marge per a la Wi-Fi); si ens endarrerim, accelera
    // molt poc (x1,05) en lloc de saltar; només salta si va 10 s tard.
    hls = new Hls({ liveSyncDuration: 3, liveMaxLatencyDuration: 10, maxLiveSyncPlaybackRate: 1.05, backBufferLength: 10 });
    hls.loadSource(SRC);
    hls.attachMedia(video);
    hls.on(Hls.Events.ERROR, (_, d) => {
      if (d.fatal) { hls.destroy(); setTimeout(startPlayer, 2000); }
    });
  } else if (video.canPlayType("application/vnd.apple.mpegurl")) {  // iPhone (Safari)
    video.src = SRC;
  }
  video.play().catch(() => {});
}

// Hora (segons UNIX) del fotograma que s'està veient, segons el flux
// (corregida amb hls_pdt_skew: ffmpeg marca l'hora uns segons avançada)
function playingTime() {
  if (hls && hls.playingDate) return hls.playingDate.getTime() / 1000 - cfg.hls_pdt_skew;
  if (video.getStartDate) {
    const d = video.getStartDate();
    if (d && !isNaN(d.getTime())) return d.getTime() / 1000 + video.currentTime - cfg.hls_pdt_skew;
  }
  return null;
}

// ---- So (els mòbils demanen un toc per sonar) --------------------------------------
const soundBtn = document.createElement("button");
soundBtn.id = "sound-btn";
soundBtn.type = "button";
soundBtn.textContent = "🔇 Toca per activar el doblatge";
document.querySelector(".stage").appendChild(soundBtn);
function setSound(on) {
  video.muted = !on;
  dubbingToggle.checked = on;
  soundBtn.hidden = on;
  if (on) video.play().catch(() => setSound(false));
}
soundBtn.addEventListener("click", () => setSound(true));
dubbingToggle.addEventListener("change", () => setSound(dubbingToggle.checked));

// ---- Subtítols sincronitzats amb el rellotge del vídeo ----------------------------------
function showSubtitle(msg) {
  subtitleOverlay.textContent = msg.text_ca;
  subtitleOverlay.classList.toggle("partial", msg.final === false);
  if (msg.final !== false) {
    subtitleHistory.push({ start: msg.start_ts, end: msg.end_ts, text: msg.text_ca });
  }
}

function tick() {
  const now = playingTime();
  // El vídeo que es veu és el de fa VIDEO_DELAY_SECONDS: la frase toca quan
  // el flux arriba a (inici de la frase + retard + offset)
  while (pending.length) {
    const msg = pending[0];
    const due = msg.start_abs + cfg.video_delay_seconds + cfg.sync_offset_seconds;
    if (now !== null && now < due) break;
    pending.shift();
    showSubtitle(msg);
  }
  if (now !== null) latencyLabel.textContent = `${(Date.now() / 1000 - now + cfg.video_delay_seconds).toFixed(1)} s`;
  requestAnimationFrame(tick);
}

function connectWebSocket() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${location.host}/ws`);
  socket.onopen = () => {
    statusBadge.textContent = "En directe";
    statusBadge.className = "badge online";
    // El doblatge ja ve dins del vídeo: no cal que el servidor ens enviï àudio
    socket.send(JSON.stringify({ type: "preferences", dubbing: false }));
  };
  socket.onclose = () => {
    statusBadge.textContent = "Desconnectat";
    statusBadge.className = "badge offline";
    setTimeout(connectWebSocket, 2000);
  };
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type !== "subtitle" || !msg.text_ca) return;
    if (msg.final === false) {                   // parcial: substitueix el pendent de la mateixa frase
      const i = pending.findIndex((m) => m.id === msg.id);
      if (i >= 0) pending.splice(i, 1);
    } else {
      for (let i = pending.length - 1; i >= 0; i--) if (pending[i].id === msg.id) pending.splice(i, 1);
    }
    pending.push(msg);
    pending.sort((a, b) => a.start_abs - b.start_abs);
  };
}

// ---- .srt --------------------------------------------------------------------------
function formatSrtTime(seconds) {
  const totalMs = Math.max(0, Math.round(seconds * 1000));
  const pad = (n, len = 2) => String(n).padStart(len, "0");
  return `${pad(Math.floor(totalMs / 3600000))}:${pad(Math.floor(totalMs / 60000) % 60)}:` +
         `${pad(Math.floor(totalMs / 1000) % 60)},${pad(totalMs % 1000, 3)}`;
}
downloadSrtBtn.addEventListener("click", () => {
  if (!subtitleHistory.length) return;
  const content = subtitleHistory
    .map((s, i) => `${i + 1}\n${formatSrtTime(s.start)} --> ${formatSrtTime(s.end)}\n${s.text}\n`)
    .join("\n");
  const url = URL.createObjectURL(new Blob([content], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = "samfaina-subtitols.srt"; a.click();
  URL.revokeObjectURL(url);
});
fontSizeRange.addEventListener("input", () => {
  subtitleOverlay.style.fontSize = `${fontSizeRange.value}px`;
});

// ---- Arrencada ---------------------------------------------------------------------
function loadConfig() {
  fetch("/health").then((r) => r.json()).then((h) => {
    cfg.video_delay_seconds = h.video_delay_seconds ?? cfg.video_delay_seconds;
    cfg.sync_offset_seconds = h.sync_offset_seconds ?? cfg.sync_offset_seconds;
    cfg.hls_pdt_skew = h.hls_pdt_skew ?? cfg.hls_pdt_skew;
  }).catch(() => {});
}
loadConfig();
setInterval(loadConfig, 15000);
startPlayer();
connectWebSocket();
requestAnimationFrame(tick);
