// The GetLekka web page. It only shows things: every decision is made on the server.
// Names and messages are always put on the page with textContent, never as HTML.
"use strict";

const SESSION_KEY = "getlekka.session";
const SAMPLE_RATE = 16000;   // what we upload: 16 kHz, 16-bit, one channel
const MAX_SECONDS = 60;

const $ = (id) => document.getElementById(id);
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

let session = loadSession();
let setup = { voice_ready: false, voice_notice: "The setup is still loading." };
let busy = false;
let recorder = null;
let askingForMicrophone = false;

// ---------- this browser's book ----------

function newSessionId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function saveSession(id) {
  try { localStorage.setItem(SESSION_KEY, id); } catch { /* private window: the book lasts until reload */ }
}

function loadSession() {
  try {
    const saved = localStorage.getItem(SESSION_KEY);
    if (/^[0-9a-f]{32}$/.test(saved)) return saved;
  } catch { /* storage is blocked */ }
  const id = newSessionId();
  saveSession(id);
  return id;
}

// ---------- drawing ----------

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function addBubble(kind, text, english, buttons = []) {
  const bubble = element("div", `bubble ${kind}`);
  bubble.append(element("div", "said", text));
  if (english) bubble.append(element("div", "english", english));
  if (buttons.length) {
    const row = element("div", "replies");
    for (const item of buttons) {
      const button = element("button", "secondary", item.title);
      button.type = "button";
      if (item.english) button.append(element("small", "", item.english));
      button.addEventListener("click", () => tap(item, row));
      row.append(button);
    }
    bubble.append(row);
  }
  $("messages").append(bubble);
  $("messages").scrollTop = $("messages").scrollHeight;
}

function addNotice(text) {
  addBubble("notice", text);
}

function fillList(list, rows, emptyText, draw) {
  list.replaceChildren(...(rows.length ? rows.map(draw) : [element("li", "empty", emptyText)]));
}

async function refreshBook() {
  const book = await request(`/api/book?session_id=${session}`);
  fillList($("dues"), book.dues, "Nobody owes you anything.", (due) => {
    const row = element("li");
    row.append(element("span", "", due.name), element("span", "amount", money.format(due.amount)));
    return row;
  });
  $("total").textContent = book.dues.length ? `Total: ${money.format(book.total)}` : "";
  fillList($("entries"), book.entries, "No entries yet.", (entry) => {
    const row = element("li", entry.status === "undone" ? "undone" : "");
    const who = entry.customer || "Cash sale";
    const due = entry.due_date ? `, due ${entry.due_date}` : "";
    row.append(element("span", "", `${who} · ${entry.kind}${due}`),
               element("span", "amount", money.format(entry.amount)));
    return row;
  });
}

// ---------- talking to the server ----------

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`The server answered ${response.status}`);
  return response.json();
}

function postJson(path, body) {
  return request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function setBusy(value) {
  busy = value;
  $("send").disabled = value;
  $("record").disabled = value;
  $("reset").disabled = value;
}

// One request at a time, then show what came back.
async function exchange(send) {
  setBusy(true);
  try {
    const result = await send();
    if (result.transcript) addBubble("me", result.transcript, "What was heard in your voice note");
    for (const reply of result.replies) addBubble("", reply.text, reply.english, reply.buttons);
    if (result.notice) addNotice(result.notice);
    await refreshBook();
  } catch (error) {
    addNotice(`That did not work: ${error.message}. Please try again.`);
  } finally {
    setBusy(false);
  }
}

function say(text) {
  if (busy || !text) return false;
  addBubble("me", text);
  exchange(() => postJson("/api/message", { session_id: session, text }));
  return true;
}

function tap(item, row) {
  if (busy) return;
  for (const button of row.children) button.disabled = true;
  addBubble("me", item.title, item.english);
  exchange(() => postJson("/api/button", { session_id: session, button_id: item.id }));
}

// ---------- voice ----------

function showRecording(on) {
  $("record").textContent = on ? "⏹ Stop and send" : "🎤 Record";
  $("record").classList.toggle("recording", on);
  $("send").disabled = on;
}

async function toggleRecording() {
  if (recorder) { recorder.stop(); return; }
  if (busy || askingForMicrophone) return;
  if (!setup.voice_ready) { addNotice(setup.voice_notice); return; }
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    addNotice("This browser cannot record here. Open the page at http://localhost or over HTTPS.");
    return;
  }

  let stream;
  askingForMicrophone = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    addNotice("The microphone could not be used. Check the browser's permission.");
    return;
  } finally {
    askingForMicrophone = false;
  }

  const chunks = [];
  const current = new MediaRecorder(stream);
  const timer = setTimeout(() => current.state === "recording" && current.stop(), MAX_SECONDS * 1000);
  current.addEventListener("dataavailable", (event) => chunks.push(event.data));
  current.addEventListener("stop", () => {
    clearTimeout(timer);
    stream.getTracks().forEach((track) => track.stop());
    recorder = null;
    showRecording(false);
    addBubble("me", "🎤 Voice note");
    exchange(async () => {
      const wav = await toWav(new Blob(chunks, { type: current.mimeType }));
      return request(`/api/voice?session_id=${session}`,
                     { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav });
    });
  });
  recorder = current;
  current.start();
  showRecording(true);
}

// Browsers record in different formats, so we turn every recording into the same WAV.
async function toWav(blob) {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const length = Math.max(1, Math.min(Math.ceil(decoded.duration * SAMPLE_RATE), MAX_SECONDS * SAMPLE_RATE));
    const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    return encodeWav(rendered.getChannelData(0), SAMPLE_RATE);
  } finally {
    context.close();
  }
}

function encodeWav(samples, rate) {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, value) => [...value].forEach((ch, i) => view.setUint8(at + i, ch.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true);        // size of this section
  view.setUint16(20, 1, true);         // plain PCM
  view.setUint16(22, 1, true);         // one channel
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);  // bytes per second
  view.setUint16(32, 2, true);         // bytes per sample
  view.setUint16(34, 16, true);        // bits per sample
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, i) => {
    const clipped = Math.max(-1, Math.min(1, sample));
    view.setInt16(44 + i * 2, clipped * (clipped < 0 ? 0x8000 : 0x7fff), true);
  });
  return new Blob([view], { type: "audio/wav" });
}

// ---------- start ----------

const READERS = {
  demo: "Demo mode: GEMINI_API_KEY is not set, so typed messages are read by simple word rules, not AI. " +
        "Amounts must be digits. Voice is off.",
  hosted: "AI mode: Google Gemini reads your messages. Text and recordings are sent to Google, " +
          "and recordings are kept on this server.",
  local: "Local AI mode: messages are read by a model on the server.",
};

async function loadSetup() {
  setup = await request("/api/status");
  const problem = !setup.typing_ready;
  $("mode").textContent = problem ? setup.typing_notice : READERS[setup.reader];
  $("mode").classList.toggle("warn", problem || setup.reader === "demo");
  $("samples").replaceChildren(...setup.samples.map((sample) => {
    const button = element("button", "", sample.text);
    button.type = "button";
    button.append(element("small", "", sample.meaning));
    button.addEventListener("click", () => say(sample.text));
    return button;
  }));
}

function greet() {
  addBubble("", "ನಮಸ್ಕಾರ! ಸಾಲ ಅಥವಾ ಪಾವತಿ ಹೇಳಿ.",
            "Hello! Tell me a credit or a payment. Your book is on the right (below on a phone).");
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (say($("text").value.trim())) $("text").value = "";
});
$("record").addEventListener("click", toggleRecording);
$("reset").addEventListener("click", () => {
  if (busy || recorder) return;
  session = newSessionId();
  saveSession(session);
  $("messages").replaceChildren();
  greet();
  refreshBook().catch(() => addNotice("Could not load the book. Please reload the page."));
});

greet();
Promise.all([loadSetup(), refreshBook()])
  .catch(() => {
    $("mode").textContent = "Could not reach the server. Please reload the page.";
    $("mode").classList.add("warn");
  });
