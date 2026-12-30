// Only part of the local preview: shows changes without losing the visible area.

import { show } from "./app.js";

const status = document.createElement("span");
status.id = "live";
status.setAttribute("role", "status");
status.textContent = "Connecting …";
document.getElementById("sidebar-toggle").before(status);

let web = null; // version of the page itself, without the layout
let data = document.getElementById("data").textContent;
let updates = 0;

function setStatus(text, connected = true) {
  status.className = connected ? "" : "disconnected";
  status.textContent = text;
}

/** Load this page again and take over its data. */
async function update() {
  const number = ++updates;
  const response = await fetch(location.href, { cache: "no-store" });
  const text = await response.text();
  if (number !== updates) return; // A newer update is on its way.
  if (!response.ok) return setStatus("Layout missing", false);
  const next = new DOMParser().parseFromString(text, "text/html").getElementById("data").textContent;
  if (next !== data) show(JSON.parse(next));
  data = next;
  setStatus(`Updated ${new Date().toLocaleTimeString("en-GB")}`);
}

const events = new EventSource("live");
events.onmessage = (e) => {
  const version = JSON.parse(e.data).web;
  if (web && web !== version) return location.reload();
  web = version;
  update().catch(() => setStatus("Disconnected", false));
};
events.onerror = () => setStatus("Disconnected", false);
