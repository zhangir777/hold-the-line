// The browser as a telephone. It speaks the same messages as Twilio Conversation Relay:
// it sends setup-free prompt, interrupt and dtmf, and receives text, play and end.
// One extra message, "scene", lights the board.

const $ = (id) => document.getElementById(id);
const body = document.body;
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const still = matchMedia("(prefers-reduced-motion: reduce)");
const WORDS_PER_SECOND = 2.6;
const ROOMS = ["fuses", "lock", "wheel"];

let line = null; // the socket
let queue = [];
let now = null; // what is sounding: { heard(), stop() }
let heard = []; // what Otto got out since the caller last spoke
let scene = { stage: "idle", scares: 0, counting: false, pressed: "" };
let ear = null; // a running SpeechRecognition
let began = 0;

/* Otto's voice */

function voice() {
  const english = speechSynthesis.getVoices().filter((v) => v.lang.startsWith("en"));
  // Only voices on this machine report which word they are at, and the wheel needs that.
  const here = english.filter((v) => v.localService);
  return here.find((v) => /David|Guy|Daniel|Mark|Ryan|Alex/.test(v.name)) || here[0] || english[0];
}

function sayAloud(text) {
  return new Promise((done) => {
    const started = performance.now();
    let reached = 0; // characters, once the voice reports words
    let timer;
    const words = text.split(/(?<=\s)/);
    const soFar = () => {
      if (reached) return text.slice(0, reached);
      const spoken = ((performance.now() - started) / 1000) * WORDS_PER_SECOND;
      return words.slice(0, Math.ceil(spoken)).join("");
    };
    const finish = () => {
      if (now !== me) return;
      now = null;
      clearInterval(timer);
      done();
    };
    const me = {
      heard: soFar,
      stop() {
        finish();
        speechSynthesis.cancel();
      },
    };
    now = me;
    $("caption").classList.toggle("long", text.length > 130);
    const show = () => ($("caption").textContent = soFar());
    timer = setInterval(show, 80);
    $("said").textContent = text;

    const silent = () => setTimeout(finish, (words.length / WORDS_PER_SECOND) * 1000 + 400);
    const chosen = window.speechSynthesis && voice();
    if (!chosen) return silent();
    const speech = new SpeechSynthesisUtterance(text);
    speech.voice = chosen;
    speech.lang = chosen.lang;
    speech.onboundary = (e) => {
      if (e.name && e.name !== "word") return;
      const rest = text.slice(e.charIndex).match(/^\s*\S+/);
      reached = e.charIndex + (rest ? rest[0].length : 0);
    };
    speech.onend = () => {
      reached = text.length;
      show();
      finish();
    };
    speech.onerror = (e) => (e.error === "canceled" || e.error === "interrupted" ? finish() : silent());
    speechSynthesis.speak(speech);
  });
}

function ringBell(source) {
  return new Promise((done) => {
    const sound = new Audio(source);
    const finish = () => {
      if (now !== me) return;
      now = null;
      done();
    };
    const me = {
      heard: () => "",
      stop() {
        sound.pause();
        finish();
      },
    };
    now = me;
    $("caption").textContent = $("said").textContent = "Count the strikes in each group.";
    sound.onended = sound.onerror = finish;
    sound.play().catch(finish);
  });
}

async function speakQueue() {
  while (!now && !ear && queue.length) {
    const item = queue.shift();
    if (item.type === "scene") show(item);
    else if (item.type === "end") return over();
    else if (item.type === "play") await ringBell(item.source);
    else if (item.token?.trim()) {
      const text = item.token.trim();
      await sayAloud(text);
      heard.push(text);
    }
  }
}

/** Stop Otto and tell him how far he got. */
function cutIn() {
  if (!now) return;
  const upTo = [...heard, now.heard()].join(" ").trim();
  // What was queued is gone, but the board keeps its place in the story.
  queue.filter((m) => m.type === "scene").forEach(show);
  queue = [];
  heard = [];
  now.stop();
  $("caption").textContent = upTo ? `${lastWords(upTo)}…` : "";
  send({ type: "interrupt", utteranceUntilInterrupt: upTo, durationUntilInterruptMs: 0 });
}

const lastWords = (text) => text.split(" ").slice(-9).join(" ").replace(/[.,…\s]+$/, "");

/* The caller */

const send = (message) => line?.readyState === WebSocket.OPEN && line.send(JSON.stringify(message));
const finished = () => ["idle", "won", "lost", "left"].includes(scene.stage);

function say(text) {
  text = text.trim();
  if (!text) return;
  cutIn();
  queue = queue.filter((m) => m.type === "scene");
  heard = [];
  $("you").textContent = `You: ${text}`;
  send({ type: "prompt", voicePrompt: text, lang: "en-US", last: true });
}

function startTalking() {
  if (!line || finished() || ear) return;
  if (scene.counting) return cutIn(); // any sound from you stops the wheel
  cutIn();
  if (!Recognition) return;
  let text = "";
  ear = new Recognition();
  ear.lang = "en-US";
  ear.continuous = ear.interimResults = true;
  ear.onresult = (e) => {
    text = [...e.results].map((r) => r[0].transcript).join(" ");
    $("you").textContent = `You: ${text}`;
  };
  ear.onerror = (e) => {
    if (e.error === "not-allowed" || e.error === "service-not-allowed") noMicrophone();
  };
  ear.onend = () => {
    ear = null;
    label();
    if (text.trim()) say(text);
    else if (!$("speak").hidden) $("you").textContent = "Nothing came through. Keep holding while you talk.";
    speakQueue();
  };
  $("you").textContent = "";
  ear.start();
  label();
}

function noMicrophone() {
  body.classList.add("mute");
  $("note").textContent = "The microphone is blocked, so type to Otto instead. When he counts, press Stop.";
  $("note").hidden = false;
  $("words").placeholder = "Type to Otto";
  $("words").focus();
}

const stopTalking = () => ear?.stop();

function press(key) {
  if (!line || finished()) return;
  tone(key);
  cutIn();
  heard = [];
  send({ type: "dtmf", digit: key });
}

const LOW = [697, 770, 852, 941];
const HIGH = [1209, 1336, 1477];
const KEYS = "123456789*0#";
let audio;
function tone(key) {
  audio ??= new AudioContext();
  const at = KEYS.indexOf(key);
  const volume = new GainNode(audio, { gain: 0.06 });
  volume.connect(audio.destination);
  for (const frequency of [LOW[Math.floor(at / 3)], HIGH[at % 3]]) {
    const wave = new OscillatorNode(audio, { frequency });
    wave.connect(volume);
    wave.start();
    wave.stop(audio.currentTime + 0.14);
  }
}

/* The board */

let end = null; // where the plug is
let flight = 0;

function spot() {
  const box = document.querySelector(".board").getBoundingClientRect();
  const room = ROOMS.indexOf(scene.stage);
  const hello = scene.stage === "hello" ? 0 : room;
  const rest = { x: box.width / 2, y: box.height - 52, up: 0 };
  if (hello < 0) return { ...rest, box };
  const jack = document.querySelectorAll(".jack")[hello].getBoundingClientRect();
  return { x: jack.left + jack.width / 2 - box.left, y: jack.top + jack.height / 2 - box.top + 20, up: 1, box };
}

function draw({ x, y, up }, box) {
  const foot = box.width / 2 + 46 * up;
  const floor = box.height - 18;
  const sag = up * 34;
  $("plug").setAttribute("transform", `translate(${x} ${y})`);
  $("cord").setAttribute(
    "d",
    `M${x} ${y + 26} C${x} ${floor + sag} ${(x + foot) / 2} ${floor + sag} ${foot} ${floor}`,
  );
}

function movePlug(jump) {
  const to = spot();
  const from = end ?? to;
  const start = performance.now();
  cancelAnimationFrame(flight);
  const step = (t) => {
    const k = jump || still.matches ? 1 : Math.min(1, Math.max(0, (t - start) / 520));
    const ease = 1 - (1 - k) ** 3;
    const mix = (a, b) => a + (b - a) * ease;
    end = { x: mix(from.x, to.x), y: mix(from.y, to.y) + Math.sin(Math.PI * k) * 40, up: mix(from.up, to.up) };
    draw(end, to.box);
    if (k < 1) flight = requestAnimationFrame(step);
  };
  step(start);
}

function show(next) {
  scene = next;
  body.dataset.stage = scene.stage;
  const solved = scene.stage === "won" ? 3 : Math.max(0, ROOMS.indexOf(scene.stage));
  document.querySelectorAll(".board li").forEach((li, i) => li.classList.toggle("lit", i < solved));
  $("scares").textContent = `Scares ${scene.scares} of 4`;
  $("pressed").textContent = scene.stage === "lock" ? scene.pressed.padEnd(3, "–") : "";
  label();
  movePlug();
}

function label() {
  const button = $("speak");
  const talking = line && !finished();
  button.hidden = !talking || ((!Recognition || body.classList.contains("mute")) && !scene.counting);
  button.classList.toggle("on", !!ear);
  button.classList.toggle("stop", scene.counting);
  button.textContent = scene.counting ? "Stop!" : ear ? "Let go to send" : "Hold to speak";
  $("typed").hidden = $("hangup").hidden = !talking;
  $("scares").hidden = !line;
  $("take").hidden = !!line;
}

/* The call */

function call() {
  audio ??= new AudioContext();
  queue = [];
  heard = [];
  began = performance.now();
  $("you").textContent = "";
  $("caption").textContent = "Ringing…";
  $("note").hidden = !!Recognition;
  if (!Recognition) noMicrophone();
  const socket = new WebSocket(`${location.origin.replace("http", "ws")}/line`);
  line = socket;
  show({ stage: "hello", scares: 0, counting: false, pressed: "" });
  socket.onmessage = (e) => {
    if (line !== socket) return;
    queue.push(JSON.parse(e.data));
    speakQueue();
  };
  socket.onclose = () => {
    if (line !== socket || queue.some((m) => m.type === "end")) return;
    over(finished() ? "" : "The line dropped. Otto is still in there.");
  };
}

function over(why = "") {
  const socket = line;
  line = null;
  ear?.abort();
  queue = [];
  now?.stop();
  socket?.close();
  $("caption").classList.remove("long");
  const took = Math.round((performance.now() - began) / 1000);
  const time = `${Math.floor(took / 60)}:${String(took % 60).padStart(2, "0")}`;
  const endings = {
    won: `The lights are back. You got Otto out in ${time}, with ${scene.scares === 1 ? "one scare" : `${scene.scares} scares`}.`,
    lost: "Otto ran for it, and the board stayed dark. The next night will be different.",
  };
  $("caption").textContent = why || endings[scene.stage] || "The line is quiet.";
  $("you").textContent = "";
  $("note").hidden = true;
  if (!endings[scene.stage]) show({ ...scene, stage: "left", counting: false });
  $("take").textContent = "Call again";
  label();
  $("take").focus();
}

/* Wiring */

for (const key of KEYS) {
  const button = document.createElement("button");
  button.textContent = key;
  button.ariaLabel = { "*": "Star, clear", "#": "Pound, ring again" }[key] ?? key;
  button.onclick = () => press(key);
  $("keys").append(button);
}

$("take").onclick = call;
$("hangup").onclick = () => over("You hung up.");
$("speak").onpointerdown = (e) => {
  if (e.button) return;
  $("speak").setPointerCapture(e.pointerId);
  startTalking();
};
$("speak").onpointerup = $("speak").onpointercancel = stopTalking;
$("speak").oncontextmenu = (e) => e.preventDefault();
$("typed").onsubmit = (e) => {
  e.preventDefault();
  say($("words").value);
  $("words").value = "";
};

const talkKey = (e) => e.code === "Space" && (e.target === body || e.target === $("speak"));
addEventListener("keydown", (e) => {
  if (e.target === $("words") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (talkKey(e) && line) {
    e.preventDefault();
    if (!e.repeat) startTalking();
  } else if (KEYS.includes(e.key) && !e.repeat) press(e.key);
});
addEventListener("keyup", (e) => talkKey(e) && stopTalking());
addEventListener("resize", () => movePlug(true));

window.speechSynthesis?.getVoices(); // Chrome loads the list on the first ask
document.fonts.ready.then(() => movePlug(true));
label();
