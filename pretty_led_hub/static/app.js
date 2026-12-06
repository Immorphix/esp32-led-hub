const state = { strips: [], scenes: [] };

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : undefined,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function hex(r, g, b) {
  const f = (v) => Math.max(0, Math.min(255, Math.round(v || 0))).toString(16).padStart(2, "0");
  return `#${f(r)}${f(g)}${f(b)}`.toUpperCase();
}

function cardHtml(s) {
  const color = hex(s.r, s.g, s.b);
  const swatch = `<div class="swatch" style="background: linear-gradient(135deg, rgb(${s.r},${s.g},${s.b}), rgb(${(s.r * 0.6) | 0},${(s.g * 0.6) | 0},${(s.b * 0.6) | 0}));"></div>`;
  return `
    <div class="strip card" data-id="${s.id}">
      <div class="strip-top">
        <input class="strip-name" data-name="${s.id}" value="${escapeHtml(s.name)}" maxlength="40" />
        <button class="power" data-power="${s.id}" type="button">${s.power ? "ВКЛ" : "ВЫКЛ"}</button>
        <button class="remove" data-remove="${s.id}" type="button" title="Удалить ленту">×</button>
      </div>
      <div class="color-row">
        <input type="color" class="color" data-color="${s.id}" value="${color}" />
        ${swatch}
        <span class="rgb" data-rgb="${s.id}">#${[s.r, s.g, s.b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("").toUpperCase()}</span>
      </div>
      <div class="bright-row">
        <label>Яркость <output data-bright-val="${s.id}">${s.bright}</output></label>
        <input type="range" class="bright" min="0" max="100" value="${s.bright}" data-bright="${s.id}" />
      </div>
    </div>`;
}

function escapeHtml(v) {
  return String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function render(strips, scenes) {
  const root = document.getElementById("strips");
  root.innerHTML = strips.map(cardHtml).join("");
  const scenesRoot = document.getElementById("scenes");
  scenesRoot.innerHTML = scenes.length
    ? scenes
        .map(
          (sc) => `
      <li class="scene-item" data-id="${sc.id}">
        <span class="name">${escapeHtml(sc.name)}</span>
        <button type="button" data-apply="${sc.id}">Применить</button>
        <button class="danger" data-del="${sc.id}" type="button">Удалить</button>
      </li>`
        )
        .join("")
    : `<li class="scene-item"><span class="name">Пока нет сцен</span><button type="button" disabled>Сохраните сцену</button></li>`;
}

async function load() {
  const data = await api("/api/state");
  state.strips = data.strips || [];
  state.scenes = data.scenes || [];
  render(state.strips, state.scenes);
}

document.getElementById("addStrip").addEventListener("click", async () => {
  await api("/api/strips", { method: "POST" });
  await load();
});

document.getElementById("saveScene").addEventListener("click", async () => {
  const name = document.getElementById("sceneName").value.trim();
  await api("/api/scenes", {
    method: "POST",
    body: JSON.stringify({ name: name || "Сцена" }),
  });
  await load();
});

document.getElementById("strips").addEventListener("click", async (e) => {
  const powerBtn = e.target.closest("[data-power]");
  if (powerBtn) {
    const id = Number(powerBtn.dataset.power);
    const strip = state.strips.find((s) => Number(s.id) === id);
    if (!strip) return;
    await api(`/api/strips/${id}/power`, {
      method: "POST",
      body: JSON.stringify({ on: !strip.power }),
    });
    await load();
    return;
  }
  const removeBtn = e.target.closest("[data-remove]");
  if (removeBtn) {
    const id = Number(removeBtn.dataset.remove);
    await api(`/api/strips/${id}/remove`, { method: "POST" });
    await load();
    return;
  }
  const applyBtn = e.target.closest("[data-apply]");
  if (applyBtn) {
    const id = Number(applyBtn.dataset.apply);
    await api(`/api/scenes/${id}/apply`, { method: "POST" });
    await load();
    return;
  }
  const delBtn = e.target.closest("[data-del]");
  if (delBtn) {
    const id = Number(delBtn.dataset.del);
    await api(`/api/scenes/${id}`, { method: "DELETE" });
    await load();
    return;
  }
});

document.getElementById("strips").addEventListener("input", async (e) => {
  const colorEl = e.target.closest("[data-color]");
  if (colorEl) {
    const id = Number(colorEl.dataset.color);
    const value = colorEl.value;
    const r = parseInt(value.slice(1, 3), 16);
    const g = parseInt(value.slice(3, 5), 16);
    const b = parseInt(value.slice(5, 7), 16);
    await api(`/api/strips/${id}/color`, {
      method: "POST",
      body: JSON.stringify({ r, g, b }),
    });
    await load();
    return;
  }
  const brightEl = e.target.closest("[data-bright]");
  if (brightEl) {
    const id = Number(brightEl.dataset.bright);
    const bright = Number(brightEl.value);
    await api(`/api/strips/${id}/brightness`, {
      method: "POST",
      body: JSON.stringify({ bright }),
    });
    await load();
    return;
  }
  const nameEl = e.target.closest("[data-name]");
  if (nameEl) {
    const id = Number(nameEl.dataset.name);
    const name = nameEl.value.trim();
    if (name) {
      await api(`/api/strips/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }).catch(() => {});
      // PATCH пока не реализован — просто перечитаем состояние.
      await load();
    }
  }
});

document.getElementById("strips").addEventListener("change", async (e) => {
  const nameEl = e.target.closest("[data-name]");
  if (nameEl) {
    const id = Number(nameEl.dataset.name);
    const name = nameEl.value.trim();
    if (name) {
      await api(`/api/strips/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }).catch(() => {});
      await load();
    }
  }
});

load();
