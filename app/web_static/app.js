// The GetLekka web page. It only shows things: every decision is made on the server.
// Names and messages are always put on the page with textContent, never as HTML.
//
// The page is in English or Kannada. Nothing is stored as finished text: the chat,
// the examples and the book are redrawn from data when the language changes.
// What the owner typed or said, and customer names, stay exactly as written.
"use strict";

const SESSION_KEY = "getlekka.session";
const LANGUAGE_KEY = "getlekka.language";
const SAMPLE_RATE = 16000;   // what we upload: 16 kHz, 16-bit, one channel
const MAX_SECONDS = 60;
const KIND_SIGNS = { credit: "+", payment: "−", sale: "₹" };

const $ = (id) => document.getElementById(id);
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
// A Kannada "letter" can be several characters, so initials are cut by grapheme.
const letters = Intl.Segmenter ? new Intl.Segmenter("kn", { granularity: "grapheme" }) : null;

let language = loadLanguage();
let session = loadSession();
let setup = null;            // what /api/status said
let chat = [];               // every message shown, as data
let book = null;             // what /api/book said last
let typing = null;           // the "working" dots, while a request is running
let busy = false;
let recorder = null;
let askingForMicrophone = false;
let newestEntry = null;      // newest entry id already shown, so new ones can be highlighted
let shownTotal = 0;
const tried = new Set();     // numbers of the examples already tapped

// ---------- what this browser remembers ----------

function remember(key, value) {
  try { localStorage.setItem(key, value); } catch { /* private window: forgotten on reload */ }
}

function recall(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function loadLanguage() {
  const saved = recall(LANGUAGE_KEY);
  if (saved === "en" || saved === "kn") return saved;
  return navigator.language.startsWith("kn") ? "kn" : "en";
}

function newSessionId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function loadSession() {
  const saved = recall(SESSION_KEY);
  if (/^[0-9a-f]{32}$/.test(saved)) return saved;
  const id = newSessionId();
  remember(SESSION_KEY, id);
  return id;
}

// ---------- words ----------

function t(key, values = {}) {
  return STRINGS[language][key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
}

function clockTime(date) {
  return new Intl.DateTimeFormat(`${language}-IN`, { hour: "numeric", minute: "2-digit" }).format(date);
}

function shortDay(date) {
  return new Intl.DateTimeFormat(`${language}-IN`, { day: "numeric", month: "short" }).format(date);
}

// ---------- the chat ----------

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function showAtBottom(node) {
  $("messages").append(node);
  $("messages").scrollTop = $("messages").scrollHeight;
  return node;
}

function bubble(kind, text, tag) {
  const node = element("div", `bubble ${kind}`);
  if (tag) node.append(element("span", "tag", tag));
  node.append(element("div", "said", text));
  return node;
}

// Receipts, questions and cancellations get their own look.
function lookOf(reply) {
  const first = reply.buttons[0]?.id ?? "";
  if (first.startsWith("undo:")) return ["saved", t("tagSaved")];
  if (first.startsWith("q:")) return ["ask", t("tagAsk")];
  if (reply.text.startsWith("↩️")) return ["undone", t("tagUndone")];
  return ["", ""];
}

function inLanguage(kannada, english) {
  return language === "en" ? english || kannada : kannada;
}

// One chat item (data) as a bubble in the current language.
function draw(item) {
  let node;
  if (item.type === "notice") return bubble("notice", item.words());
  if (item.type === "greeting") {
    node = bubble("", t("greeting"));
  } else if (item.type === "mine") {
    node = bubble("me", item.words(), item.tag ? t(item.tag) : "");
  } else {
    const [kind, tag] = lookOf(item.reply);
    node = bubble(kind, inLanguage(item.reply.text, item.reply.english), tag);
    if (item.reply.buttons.length) {
      const row = element("div", "replies");
      for (const choice of item.reply.buttons) {
        const button = element("button", "", inLanguage(choice.title, choice.english));
        button.type = "button";
        button.disabled = item.used;
        button.addEventListener("click", () => tap(item, choice));
        row.append(button);
      }
      node.append(row);
    }
  }
  node.append(element("span", "time", clockTime(item.at)));
  return node;
}

function add(item) {
  item.at = new Date();
  chat.push(item);
  showAtBottom(draw(item));
}

function addNotice(words) {
  add({ type: "notice", words });
}

function redrawChat() {
  $("messages").replaceChildren(...chat.map(draw));
  if (typing) $("messages").append(typing);
  $("messages").scrollTop = $("messages").scrollHeight;
}

function showTyping() {
  const dots = element("div", "bubble typing");
  dots.setAttribute("aria-label", t("working"));
  dots.append(element("i"), element("i"), element("i"));
  return showAtBottom(dots);
}

// ---------- the credit book ----------

function fillList(list, rows, emptyText, drawRow) {
  list.replaceChildren(...(rows.length ? rows.map(drawRow) : [element("li", "empty", emptyText)]));
}

function initial(name) {
  if (letters) return letters.segment(name)[Symbol.iterator]().next().value.segment;
  return Array.from(name)[0];
}

// The total counts up or down to its new value.
function showTotal(value) {
  const from = shownTotal;
  shownTotal = value;
  const finish = () => { if (shownTotal === value) $("total").textContent = money.format(value); };
  if (from === value || document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    finish();
    return;
  }
  const started = performance.now();
  const step = (now) => {
    const part = Math.max(0, Math.min(1, (now - started) / 500));
    if (shownTotal !== value || part === 1) return;
    $("total").textContent = money.format(Math.round(from + (value - from) * part));
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  setTimeout(finish, 550);
}

function dueRow(due, largest) {
  const row = element("li");
  const middle = element("div");
  const bar = element("span", "bar");
  bar.style.width = `${Math.max(4, (due.amount / largest) * 100)}%`;
  middle.append(element("span", "name", due.name), bar);
  row.append(element("span", "badge", initial(due.name)), middle, element("span", "amount", money.format(due.amount)));
  return row;
}

function entryRow(entry, isNew) {
  const undone = entry.status === "undone";
  const details = [t(entry.kind)];
  if (entry.due_date) {
    const [year, month, day] = entry.due_date.split("-").map(Number);
    details.push(t("due", { date: shortDay(new Date(year, month - 1, day)) }));
  }
  details.push(undone ? t("undone") : clockTime(new Date(entry.created_at)));

  const row = element("li", [entry.kind, undone ? "undone" : "", isNew ? "fresh" : ""].join(" ").trim());
  const middle = element("div");
  middle.append(element("span", "name", entry.customer || t("sale")),
                element("span", "detail", details.join(" · ")));
  row.append(element("span", "badge", KIND_SIGNS[entry.kind]), middle,
             element("span", "amount", money.format(entry.amount)));
  return row;
}

function drawBook(seen) {
  if (!book) return;
  showTotal(book.total);
  $("count").textContent = book.dues.length;
  const largest = book.dues[0]?.amount ?? 1;     // the list comes biggest first
  fillList($("dues"), book.dues, t("noDues"), (due) => dueRow(due, largest));
  fillList($("entries"), book.entries, t("noEntries"),
           (entry) => entryRow(entry, seen !== null && entry.id > seen));
}

async function refreshBook() {
  book = await request(`/api/book?session_id=${session}`);
  drawBook(newestEntry);
  newestEntry = book.entries[0]?.id ?? 0;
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
  document.body.classList.toggle("listening", value);   // moves the logo's sound waves
  for (const control of [$("send"), $("record"), $("reset"), ...$("samples").querySelectorAll("button")]) {
    control.disabled = value;
  }
}

// Bring the whole chat on screen if the headline or the examples have pushed it off.
function showChat() {
  const phone = document.querySelector(".phone");
  const box = phone.getBoundingClientRect();
  if (box.top < 60 || box.bottom > innerHeight) phone.scrollIntoView({ block: "start", behavior: "smooth" });
}

// The server's notice in the chosen language, when it is one we know.
function serverNotice(code, fallback) {
  return () => {
    if (code === "typing_no_key") return t("typingNoKey");
    if (code !== "voice_no_key") return fallback;
    return setup?.reader === "demo" ? `${t("voiceNoKey")} ${t("typingWorks")}` : t("voiceNoKey");
  };
}

// One request at a time, then show what came back.
async function exchange(send) {
  setBusy(true);
  showChat();
  typing = showTyping();
  const stopTyping = () => { typing?.remove(); typing = null; };
  try {
    const result = await send();
    stopTyping();
    if (result.transcript) add({ type: "mine", words: () => result.transcript, tag: "heard" });
    for (const reply of result.replies) add({ type: "reply", reply, used: false });
    if (result.notice) addNotice(serverNotice(result.notice_code, result.notice));
    await refreshBook();
  } catch (error) {
    console.error(error);
    addNotice(() => t("failed"));
  } finally {
    stopTyping();
    setBusy(false);
  }
}

// `words` gives the owner's message in the current language.
function say(words) {
  const text = words();
  if (busy || recorder || !text) return false;
  add({ type: "mine", words });
  exchange(() => postJson("/api/message", { session_id: session, text }));
  return true;
}

function tap(item, choice) {
  if (busy || recorder) return;
  item.used = true;
  add({ type: "mine", words: () => inLanguage(choice.title, choice.english) });
  redrawChat();
  exchange(() => postJson("/api/button", { session_id: session, button_id: choice.id }));
}

// ---------- voice ----------

function voiceHint() {
  return setup?.voice_ready ? t("voiceReadyHint") : t("voiceOffHint");
}

function showRecording(on) {
  document.body.classList.toggle("listening", on);
  $("record").classList.toggle("recording", on);
  $("record").setAttribute("aria-label", t(on ? "stopSend" : "record"));
  $("send").disabled = on;
  $("record-hint").textContent = on ? t("recording", { time: "0:00" }) : voiceHint();
}

async function toggleRecording() {
  if (recorder) { recorder.stop(); return; }
  if (busy || askingForMicrophone || !setup) return;
  if (!setup.voice_ready) { addNotice(serverNotice(setup.voice_code, setup.voice_notice)); return; }
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    addNotice(() => t("noRecorder"));
    return;
  }

  let stream;
  askingForMicrophone = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    addNotice(() => t("noMic"));
    return;
  } finally {
    askingForMicrophone = false;
  }

  const chunks = [];
  const current = new MediaRecorder(stream);
  const started = Date.now();
  const ticker = setInterval(() => {
    const seconds = Math.floor((Date.now() - started) / 1000);
    const time = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    $("record-hint").textContent = t("recording", { time });
    if (seconds >= MAX_SECONDS && current.state === "recording") current.stop();
  }, 500);
  current.addEventListener("dataavailable", (event) => chunks.push(event.data));
  current.addEventListener("stop", () => {
    clearInterval(ticker);
    stream.getTracks().forEach((track) => track.stop());
    recorder = null;
    showRecording(false);
    add({ type: "mine", words: () => t("voiceNote") });
    const spoken = language;      // the language chosen when the note was sent
    exchange(async () => {
      const wav = await toWav(new Blob(chunks, { type: current.mimeType }));
      return request(`/api/voice?session_id=${session}&language=${spoken}`,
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

// ---------- the examples and the setup ----------

function sampleItem(_, number) {
  const item = element("li", tried.has(number) ? "tried" : "");
  const button = element("button");
  const sample = setup.samples[language][number];
  button.type = "button";
  button.disabled = busy;
  button.append(element("span", "", sample.text), element("small", "", sample.meaning));
  button.addEventListener("click", () => {
    if (!say(() => setup.samples[language][number].text)) return;
    tried.add(number);
    item.classList.add("tried");
  });
  item.append(button);
  return item;
}

function drawSetup() {
  if (!setup) return;
  const name = { demo: "Demo", hosted: "Hosted", local: "Local" }[setup.reader];
  $("reader").textContent = name ? t(`reader${name}`) : setup.reader;
  const problem = !setup.typing_ready;
  let banner = name ? t(`mode${name}`) : "";
  if (problem) banner = serverNotice(setup.typing_code, setup.typing_notice)();
  $("mode").textContent = banner;
  $("mode").classList.toggle("warn", problem || setup.reader === "demo");
  $("record").classList.toggle("off", !setup.voice_ready);
  if (!recorder) $("record-hint").textContent = voiceHint();
  $("samples").replaceChildren(...setup.samples[language].map(sampleItem));
}

// ---------- language ----------

function showLanguage() {
  document.documentElement.lang = language;
  document.title = t("title");
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
  for (const node of document.querySelectorAll("[data-i18n-label]")) {
    node.setAttribute("aria-label", t(node.dataset.i18nLabel));
  }
  for (const node of document.querySelectorAll("[data-i18n-placeholder]")) {
    node.placeholder = t(node.dataset.i18nPlaceholder);
  }
  for (const button of $("languages").children) {
    button.setAttribute("aria-pressed", String(button.dataset.language === language));
  }
  if (recorder) $("record").setAttribute("aria-label", t("stopSend"));
  else $("record-hint").textContent = voiceHint();
  drawSetup();            // replaces the "checking" and "connecting" words once we know
  redrawChat();
  drawBook(newestEntry);
}

function chooseLanguage(chosen) {
  if (chosen === language) return;
  language = chosen;
  remember(LANGUAGE_KEY, chosen);
  showLanguage();
}

// ---------- start ----------

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const typed = $("text").value.trim();
  if (say(() => typed)) $("text").value = "";
});
$("record").addEventListener("click", toggleRecording);
$("languages").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) chooseLanguage(button.dataset.language);
});
$("reset").addEventListener("click", () => {
  if (busy || recorder) return;
  session = newSessionId();
  remember(SESSION_KEY, session);
  newestEntry = null;
  tried.clear();
  chat = [];
  drawSetup();
  redrawChat();
  add({ type: "greeting" });
  refreshBook().catch(() => addNotice(() => t("noBook")));
});

showLanguage();
add({ type: "greeting" });
Promise.all([request("/api/status").then((status) => { setup = status; drawSetup(); }), refreshBook()])
  .catch(() => {
    $("mode").textContent = t("noServer");
    $("mode").classList.add("warn");
  });
