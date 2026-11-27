"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const DEFAULT_ZONES = {
  warning: { x: 0.10, y: 0.30, w: 0.80, h: 0.50 },
  critical: { x: 0.20, y: 0.40, w: 0.60, h: 0.30 },
};
const ZONE_WARNA = { warning: "#f2c94c", critical: "#ff5b6e" };
const MIN_SIZE = 0.02;

let currentPage = "monitoring";
let stateData = null;
let statsData = null;
let zonesData = null;
let draft = null;
let selected = { jenis: "warning", index: 0 };
let editMode = "move";
let drag = null;

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

const post = (path, body = {}) =>
  api(path, { method: "POST", body: JSON.stringify(body) });

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function notify(pesan) {
  let toast = $("#toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "toast";
    document.body.appendChild(toast);
  }
  toast.textContent = pesan;
  toast.classList.add("show");
  clearTimeout(notify._timer);
  notify._timer = setTimeout(() => toast.classList.remove("show"), 2600);
}

function jamIndonesia(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return escapeHtml(iso);
  return d.toLocaleTimeString("id-ID", { hour12: false });
}

function tanggalIndonesia(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return escapeHtml(iso);
  return d.toLocaleDateString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function updateClock() {
  const now = new Date();
  $("#tanggal").textContent = now.toLocaleDateString("id-ID", {
    weekday: "long",
    day: "2-digit",
    month: "long",
    year: "numeric",
  });
  $("#jam").textContent = now.toLocaleTimeString("id-ID", { hour12: false });
}

/* ------------------------------------------------------------------ */
/* Navigasi                                                            */
/* ------------------------------------------------------------------ */
function bukaHalaman(nama) {
  currentPage = nama;
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === nama));
  $$(".page").forEach((p) => p.classList.remove("active"));

  const dikenal = ["monitoring", "statistics", "zones"];
  if (dikenal.includes(nama)) {
    $(`#page-${nama}`).classList.add("active");
    if (nama === "statistics") refreshStats();
    if (nama === "zones") refreshZones();
  } else {
    $("#placeholderTitle").textContent =
      $$(".nav-item").find((b) => b.dataset.page === nama)?.textContent.trim() || "Halaman";
    $("#page-placeholder").classList.add("active");
  }
}

$$('[data-page]').forEach((el) =>
  el.addEventListener("click", (e) => {
    e.preventDefault();
    bukaHalaman(el.dataset.page);
  })
);

/* ------------------------------------------------------------------ */
/* Monitoring                                                         */
/* ------------------------------------------------------------------ */
function renderStatus(s) {
  const palang = $("#stPalang");
  palang.textContent = s.palang;
  palang.className = s.palang === "TERTUTUP" ? "badge badge-red" : "badge badge-green";
  $("#stMode").textContent = s.mode === "STANDBY" ? "STANDBY" : "AKTIF Deteksi";
  const zona = $("#stZona");
  zona.textContent = s.zona_status;
  zona.className = s.zona_status === "CLEAR" ? "badge badge-green" : "badge badge-red";
  const aktif = Boolean(s.alarm?.aktif);
  $("#stSirine").textContent = aktif ? "AKTIF" : "NONAKTIF";
  $("#stSirine").className = aktif ? "badge badge-red" : "badge badge-muted";
  $("#stLamp").textContent = aktif ? "AKTIF" : "NONAKTIF";
  $("#stLamp").className = aktif ? "badge badge-red" : "badge badge-muted";
  $("#stKom").textContent = s.komunikasi;

  const btnGate = $("#btnGate");
  btnGate.textContent = s.palang === "TERTUTUP" ? "Simulasikan Palang TERBUKA" : "Simulasikan Palang TERTUTUP";
  $("#btnMode").textContent = s.mode === "STANDBY" ? "Mode AKTIF" : "Mode STANDBY";

  $("#recStatus").textContent = s.recording ? "REC AKTIF" : "REC OFF";
  $("#recStatus").className = s.recording ? "badge badge-red" : "badge badge-muted";
  $("#btnRec").classList.toggle("active", Boolean(s.recording));
  $("#frameInfo").textContent = `${s.objek?.length || 0} objek terdeteksi · ${s.waktu || ""}`;
}

function renderObjek(s) {
  const daftar = s.objek || [];
  $("#objekCount").textContent = `(${daftar.length})`;
  const events = s.events || [];
  $("#objectList").innerHTML = daftar.length
    ? daftar
        .map((o) => {
          const related = events.find((e) => e.tracking_id === o.id && e.crop_path);
          const gambar = related?.crop_path ? `/${related.crop_path}` : "";
          const badge =
            o.zona === "CRITICAL" || o.zona === "critical"
              ? "badge badge-red"
              : o.zona === "WARNING" || o.zona === "warning"
              ? "badge badge-yellow"
              : "badge badge-muted";
          const labelZona =
            o.zona === "CRITICAL" || o.zona === "critical"
              ? "Zona Kritis"
              : o.zona === "WARNING" || o.zona === "warning"
              ? "Zona Warning"
              : "Normal";
          return `<div class="object-row">
            ${gambar ? `<img src="${escapeHtml(gambar)}" alt="crop">` : '<div class="thumb-kosong">—</div>'}
            <div class="meta">
              <div class="jenis">${escapeHtml(o.jenis)} · ID ${escapeHtml(o.id ?? "-")}</div>
              <div class="sub">Confidence ${Number(o.confidence).toFixed(2)}</div>
            </div>
            <span class="badge-zone ${badge}">${labelZona}</span>
          </div>`;
        })
        .join("")
    : '<div class="empty">Belum ada objek.</div>';
}

function deskripsiEvent(e) {
  if (e.zona === "CLEAR") return "Area Clear";
  const zona = e.zona === "CRITICAL" ? "Zona Kritis" : "Zona Warning";
  return `Objek di ${zona}, ${escapeHtml(e.jenis)}, 1 objek`;
}

function renderEvents(events) {
  $("#recentEvents").innerHTML = events.length
    ? events
        .map((e) => {
          const kelas = e.zona.toLowerCase();
          const gambar = e.crop_path ? `/${e.crop_path}` : "";
          const play = e.clip_path
            ? `<a href="/${escapeHtml(e.clip_path)}" target="_blank" rel="noopener">▶ Klip</a>`
            : "";
          return `<div class="event-card ${kelas}">
            ${gambar ? `<img src="${escapeHtml(gambar)}" alt="kejadian">` : '<div class="thumb-kosong">—</div>'}
            <div style="flex:1">
              <div class="desc">${deskripsiEvent(e)}</div>
              <div class="waktu">${tanggalIndonesia(e.waktu)} ${jamIndonesia(e.waktu)} · Palang ${escapeHtml(e.status_palang)}</div>
            </div>
            ${play}
          </div>`;
        })
        .join("")
    : '<div class="empty">Belum ada kejadian.</div>';
}

function renderPerangkat(p) {
  if (!p || !Object.keys(p).length) {
    $("#deviceStatus").innerHTML = '<div class="empty">Perangkat belum dibaca.</div>';
    return;
  }
  const items = [
    ["Kamera", p.kamera],
    ["AI Engine", p.ai],
    ["I/O (DI/DO)", p.io],
    ["Penyimpanan", `${p.penyimpanan?.persen ?? 0}% · ${p.penyimpanan?.gb ?? 0} GB`],
    ["Suhu Sistem", `${p.suhu ?? "-"} °C`],
    ["Komunikasi", p.kamera === "Simulasi" ? "Simulasi" : "Terhubung"],
  ];
  $("#deviceStatus").innerHTML = items
    .map(
      ([label, nilai]) => `<div class="device-item">
        <div class="label">${label}</div><div class="value">${escapeHtml(nilai)}</div>
        ${label === "Penyimpanan" ? `<div class="progress"><i style="width:${Math.min(100, p.penyimpanan?.persen || 0)}%"></i></div>` : ""}
      </div>`
    )
    .join("");
}

function setDonut(el, segmen) {
  const total = segmen.reduce((a, b) => a + b.value, 0);
  if (!total) {
    el.style.background = "conic-gradient(#1d3b57 0 100%)";
    return "#1d3b57 0 100%";
  }
  let posisi = 0;
  const bagian = segmen
    .filter((s) => s.value > 0)
    .map((s) => {
      const awal = posisi;
      posisi += (s.value / total) * 100;
      return `${s.color} ${awal.toFixed(2)}% ${posisi.toFixed(2)}%`;
    })
    .join(", ");
  el.style.background = `conic-gradient(${bagian})`;
  return bagian;
}

function renderStatistikHariIni(kpi) {
  const labels = [
    ["Mobil", "Mobil"],
    ["Motor", "Motor"],
    ["TruckBus", "Truk/Bus"],
    ["PejalanKaki", "Pejalan Kaki"],
  ];
  $("#todayStats").innerHTML = labels
    .map(
      ([key, label]) => `<div class="mini-kpi"><div class="n">${kpi?.[key]?.value ?? 0}</div><div class="l">${label}</div></div>`
    )
    .join("");

  const total = kpi?.Total?.value ?? 0;
  const critical = kpi?.Pelanggaran?.value ?? 0;
  const warning = kpi?.Peringatan?.value ?? 0;
  const normal = Math.max(0, total - critical - warning);
  const segmen = [
    { value: critical, color: "#ff5b6e" },
    { value: warning, color: "#f2c94c" },
    { value: normal, color: "#2ecc71" },
  ];
  setDonut($("#todayDonut"), segmen);
  $("#todayLegend").innerHTML = segmen
    .map(
      (s, i) =>
        `<div><i class="dot" style="background:${s.color}"></i>${["Zona Kritis", "Zona Warning", "Lewat Normal"][i]}: <b>${s.value}</b></div>`
    )
    .join("");
}

async function refreshState() {
  try {
    stateData = await api("/api/state");
    renderStatus(stateData);
    renderObjek(stateData);
    renderEvents(stateData.events || []);
    renderPerangkat(stateData.perangkat);
    renderStatistikHariIni(stateData.statistik_hari_ini);
  } catch (err) {
    console.error("Gagal memuat state", err);
  }
}

/* ------------------------------------------------------------------ */
/* Statistics                                                         */
/* ------------------------------------------------------------------ */
function renderKpi(kpi) {
  const items = [
    ["Mobil", "Mobil"],
    ["Motor", "Motor"],
    ["TruckBus", "Truk/Bus"],
    ["PejalanKaki", "Pejalan Kaki"],
    ["Pelanggaran", "Pelanggaran"],
    ["Peringatan", "Peringatan"],
    ["Total", "Total Kendaraan"],
  ];
  $("#statsKpi").innerHTML = items
    .map(([key, label]) => {
      const v = kpi?.[key] || { value: 0, delta: 0 };
      const naik = v.delta >= 0;
      return `<div class="kpi"><div class="l">${label}</div><div class="n">${v.value}</div>
        <div class="delta ${naik ? "up" : "down"}">${naik ? "▲" : "▼"} ${Math.abs(v.delta)}%</div></div>`;
    })
    .join("");
}

function renderBarChart(el, data) {
  const maks = Math.max(1, ...data.map((d) => d.value));
  el.innerHTML = data
    .map(
      (d) => `<div class="bar-group">
        <div class="bar-value">${d.value}</div>
        <div class="bar ${d.kelas || ""}" style="height:${(d.value / maks) * 88}%"></div>
        <div class="bar-label">${escapeHtml(d.label)}</div>
      </div>`
    )
    .join("");
}

function renderLineChart(tren) {
  const el = $("#trendChart");
  if (!tren.length) {
    el.innerHTML = '<div class="empty">Belum ada data pada periode ini.</div>';
    return;
  }
  const seri = [
    ["Total", "#2f80ed"],
    ["Mobil", "#2ecc71"],
    ["Motor", "#f2c94c"],
    ["TruckBus", "#ff9f43"],
    ["Pelanggaran", "#ff5b6e"],
  ];
  const W = 800;
  const H = 190;
  const pad = 30;
  const maks = Math.max(
    1,
    ...tren.map((d) => Math.max(...seri.map(([k]) => Number(d[k]) || 0)))
  );
  const x = (i) => pad + (i * (W - 2 * pad)) / Math.max(1, tren.length - 1);
  const y = (v) => H - pad - (v / maks) * (H - 2 * pad);
  let svg = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">`;
  for (let g = 0; g <= 4; g++) {
    const yy = pad + (g * (H - 2 * pad)) / 4;
    svg += `<line x1="${pad}" y1="${yy}" x2="${W - pad}" y2="${yy}" stroke="#1d3b57" stroke-width="1"/>
      <text x="2" y="${yy + 4}" fill="#8fa8c4" font-size="10">${Math.round((maks * (4 - g)) / 4)}</text>`;
  }
  seri.forEach(([key, warna]) => {
    const poin = tren.map((d, i) => `${x(i)},${y(Number(d[key]) || 0)}`).join(" ");
    svg += `<polyline points="${poin}" fill="none" stroke="${warna}" stroke-width="2" vector-effect="non-scaling-stroke"/>`;
  });
  tren.forEach((d, i) => {
    svg += `<text x="${x(i)}" y="${H - 8}" fill="#8fa8c4" font-size="10" text-anchor="middle">${escapeHtml(d.jam)}:00</text>`;
  });
  svg += "</svg>";
  el.innerHTML = svg;
}

function renderHarian(harian) {
  const el = $("#dailyChart");
  if (!harian.length) {
    el.innerHTML = '<div class="empty">Belum ada data 7 hari terakhir.</div>';
    return;
  }
  const maks = Math.max(1, ...harian.map((d) => d.Total));
  el.innerHTML = harian
    .map((d) => {
      const tinggi = (d.Total / maks) * 88;
      const mobil = d.Total ? (d.Mobil / d.Total) * 100 : 0;
      const motor = d.Total ? (d.Motor / d.Total) * 100 : 0;
      const berat = d.Total ? (d.TruckBus / d.Total) * 100 : 0;
      return `<div class="bar-group">
        <div class="bar-value">${d.Total}</div>
        <div class="stack" style="height:${tinggi}%">
          <i style="height:${mobil}%;background:#2f80ed"></i>
          <i style="height:${motor}%;background:#2ecc71"></i>
          <i style="height:${berat}%;background:#f2c94c"></i>
        </div>
        <div class="bar-label">${escapeHtml(d.hari)}</div>
      </div>`;
    })
    .join("");
}

function renderTop(rows) {
  $("#topViolations").innerHTML = rows.length
    ? rows
        .map(
          (r, i) => `<tr>
            <td>${i + 1}</td>
            <td>${tanggalIndonesia(r.waktu)} ${jamIndonesia(r.waktu)}</td>
            <td>${escapeHtml(r.jenis)}</td>
            <td>${Number(r.durasi || 0).toFixed(1)} detik</td>
            <td>${r.crop ? `<img src="/${escapeHtml(r.crop)}" alt="cuplikan">` : "-"}${r.clip ? `<a class="link" href="/${escapeHtml(r.clip)}" target="_blank" rel="noopener">▶</a>` : ""}</td>
          </tr>`
        )
        .join("")
    : '<tr><td colspan="5" class="empty">Belum ada pelanggaran.</td></tr>';
}

async function refreshStats() {
  const periode = $("#filterPeriode").value;
  const tanggal = $("#filterTanggal").value;
  const query = new URLSearchParams({ periode });
  if (tanggal) query.set("tanggal", tanggal);
  try {
    statsData = await api(`/api/stats?${query}`);
    renderKpi(statsData.kpi);
    renderBarChart($("#zoneChart"), [
      { label: "Warning", value: statsData.zona.warning, kelas: "warning" },
      { label: "Critical", value: statsData.zona.critical, kelas: "critical" },
      { label: "Pelanggaran", value: statsData.zona.pelanggaran, kelas: "critical" },
    ]);
    const komposisi = statsData.komposisi || {};
    const segmen = [
      { value: komposisi.Mobil || 0, color: "#2f80ed" },
      { value: komposisi.Motor || 0, color: "#2ecc71" },
      { value: komposisi.TruckBus || 0, color: "#f2c94c" },
      { value: komposisi.PejalanKaki || 0, color: "#8fa8c4" },
    ];
    setDonut($("#compositionDonut"), segmen);
    $("#compositionLegend").innerHTML = segmen
      .map(
        (s, i) =>
          `<div><i class="dot" style="background:${s.color}"></i>${["Mobil", "Motor", "Truk/Bus", "Pejalan Kaki"][i]}: <b>${s.value}</b></div>`
      )
      .join("");
    const perHari = $("#filterResolusi").value === "Per Hari";
    const tren = perHari
      ? (statsData.harian || []).map((d) => ({
          jam: d.hari,
          Total: d.Total,
          Mobil: d.Mobil,
          Motor: d.Motor,
          TruckBus: d.TruckBus,
          Pelanggaran: 0,
        }))
      : statsData.trend || [];
    renderLineChart(tren);
    renderHarian(statsData.harian || []);
    renderTop(statsData.top_pelanggaran || []);
  } catch (err) {
    console.error("Gagal memuat statistik", err);
  }
}

["#filterPeriode", "#filterTanggal", "#filterResolusi"].forEach((sel) =>
  $(sel).addEventListener("change", refreshStats)
);
$("#btnExport").addEventListener("click", () => {
  window.location.href = "/api/export";
});

/* ------------------------------------------------------------------ */
/* Zone configuration                                                 */
/* ------------------------------------------------------------------ */
function salin(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function trapezoid(rect) {
  const inset = Math.min(rect.w * 0.06, rect.w / 3);
  return [
    [rect.x + inset, rect.y],
    [rect.x + rect.w - inset, rect.y],
    [rect.x + rect.w, rect.y + rect.h],
    [rect.x, rect.y + rect.h],
  ];
}

function bboxFromPoints(points) {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  return {
    x,
    y,
    w: Math.max(Math.max(...xs) - x, MIN_SIZE),
    h: Math.max(Math.max(...ys) - y, MIN_SIZE),
  };
}

function sinkronBBox(zona) {
  const b = bboxFromPoints(zona.points);
  zona.x = b.x;
  zona.y = b.y;
  zona.w = b.w;
  zona.h = b.h;
}

function pointsOf(zona) {
  const mentah = zona.points;
  if (
    Array.isArray(mentah) &&
    mentah.length >= 3 &&
    mentah.every(
      (p) =>
        Array.isArray(p) &&
        p.length === 2 &&
        Number.isFinite(p[0]) &&
        Number.isFinite(p[1])
    )
  ) {
    return mentah.map((p) => [p[0], p[1]]);
  }
  return trapezoid(zona);
}

function polyPoints(zona, w, h) {
  return pointsOf(zona).map(([x, y]) => [x * w, y * h]);
}

function bentukZona(data) {
  const zona = { ...data };
  zona.points = pointsOf(zona);
  sinkronBBox(zona);
  return zona;
}

function daftarZona(data) {
  const items = Array.isArray(data) ? data : [data];
  return items.filter(Boolean).map(bentukZona);
}

function drawZones() {
  const canvas = $("#zoneCanvas");
  const wrap = $("#zoneCanvasWrap");
  if (!canvas || !draft || !wrap.clientWidth) return;
  const w = wrap.clientWidth;
  const h = wrap.clientHeight;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  for (const jenis of ["warning", "critical"]) {
    (draft[jenis] || []).forEach((zona, index) => {
      const pts = polyPoints(zona, w, h);
      const warna = ZONE_WARNA[jenis];
      const dipilih = selected.jenis === jenis && selected.index === index;
      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      pts.slice(1).forEach((p) => ctx.lineTo(p[0], p[1]));
      ctx.closePath();
      ctx.fillStyle =
        jenis === "warning" ? "rgba(242,201,76,.16)" : "rgba(255,91,110,.18)";
      ctx.fill();
      ctx.strokeStyle = warna;
      ctx.lineWidth = dipilih ? 3 : 2;
      ctx.stroke();

      ctx.fillStyle = warna;
      ctx.font = "600 12px Segoe UI, sans-serif";
      ctx.fillText(
        `${jenis.toUpperCase()} ${index + 1}  W:${(zona.w * 100).toFixed(0)}% H:${(zona.h * 100).toFixed(0)}%`,
        zona.x * w + 6,
        Math.max(14, zona.y * h + 16)
      );

      if (dipilih) {
        pts.forEach(([sx, sy]) => {
          ctx.fillStyle = "#ffffff";
          ctx.strokeStyle = warna;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.rect(sx - 5, sy - 5, 10, 10);
          ctx.fill();
          ctx.stroke();
        });
      }
    });
  }
}

function zonaTerpilih() {
  return draft?.[selected.jenis]?.[selected.index] || null;
}

function ubahBBox(zona, field, nilai) {
  const lama = bboxFromPoints(zona.points);
  const baru = { ...lama };
  if (field === "x") baru.x = nilai;
  else if (field === "y") baru.y = nilai;
  else if (field === "w") baru.w = Math.max(MIN_SIZE, nilai);
  else baru.h = Math.max(MIN_SIZE, nilai);

  baru.x = Math.min(1 - MIN_SIZE, Math.max(0, baru.x));
  baru.y = Math.min(1 - MIN_SIZE, Math.max(0, baru.y));
  baru.w = Math.min(1 - baru.x, Math.max(MIN_SIZE, baru.w));
  baru.h = Math.min(1 - baru.y, Math.max(MIN_SIZE, baru.h));

  const sx = lama.w > 0 ? baru.w / lama.w : 1;
  const sy = lama.h > 0 ? baru.h / lama.h : 1;
  zona.points = zona.points.map(([x, y]) => [
    Math.min(1, Math.max(0, baru.x + (x - lama.x) * sx)),
    Math.min(1, Math.max(0, baru.y + (y - lama.y) * sy)),
  ]);
  sinkronBBox(zona);
}

function renderZoneInputs() {
  const zona = zonaTerpilih();
  if (!zona) {
    $("#zoneInputs").innerHTML = '<div class="empty">Belum ada zona.</div>';
    return;
  }
  const labels = [
    ["x", "Posisi X (%)"],
    ["y", "Posisi Y (%)"],
    ["w", "Lebar (%)"],
    ["h", "Tinggi (%)"],
  ];
  $("#zoneInputs").innerHTML = labels
    .map(
      ([field, label]) => `<label>${label}
        <input type="number" min="0" max="100" step="1" data-field="${field}" value="${(zona[field] * 100).toFixed(1)}">
      </label>`
    )
    .join("");
  $$("#zoneInputs input").forEach((input) => {
    input.addEventListener("input", () => {
      const angka = Number(input.value);
      if (!Number.isFinite(angka)) return;
      const nilai = Math.min(100, Math.max(0, angka)) / 100;
      const zona = zonaTerpilih();
      if (!zona) return;
      ubahBBox(zona, input.dataset.field, nilai);
      renderZoneInputsRefresh();
    });
  });
}

function renderZoneInputsRefresh() {
  drawZones();
  renderZoneInfo();
}

function renderZoneInfo() {
  if (!zonesData) return;
  const baris = (jenis, label) =>
    (draft[jenis] || [])
      .map(
        (z, i) =>
          `<div><span>${label} ${i + 1} (X,Y,W,H)</span><strong>${z.x.toFixed(2)}, ${z.y.toFixed(2)}, ${z.w.toFixed(2)}, ${z.h.toFixed(2)}</strong></div>`
      )
      .join("");
  $("#zoneInfo").innerHTML = `
    <div><span>Resolusi kamera</span><strong>2688 x 1520</strong></div>
    <div><span>Jumlah kotak</span><strong>${(draft.warning || []).length} kuning · ${(draft.critical || []).length} merah</strong></div>
    ${baris("warning", "Warning")}
    ${baris("critical", "Critical")}
    <div><span>Versi aktif</span><strong>${escapeHtml(zonesData.version)} <span class="badge badge-green">Aktif</span></strong></div>
    <div><span>Perubahan terakhir</span><strong>${escapeHtml(zonesData.updated_at || "-")}</strong></div>
    <div><span>Administrator</span><strong>${escapeHtml(zonesData.admin || "-")}</strong></div>`;
}

function pilihZona(jenis, index = 0) {
  selected = { jenis, index };
  $$(".seg").forEach((b) => b.classList.toggle("active", b.dataset.zona === jenis));
  renderZoneInputs();
  drawZones();
}

function setMode(mode) {
  editMode = mode;
  $("#btnModePilih").classList.toggle("ghost", mode !== "move");
  $("#btnResize").classList.toggle("ghost", mode !== "resize");
  $("#zoneHint").textContent =
    mode === "resize"
      ? "Tarik titik putih untuk mengubah satu sudut. Geser tengah polygon untuk memindah."
      : "Geser tengah polygon untuk memindah. Tarik titik putih untuk mengubah satu sudut.";
  drawZones();
}

function posisiPointer(e) {
  const box = $("#zoneCanvas").getBoundingClientRect();
  return {
    x: Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)),
    y: Math.min(1, Math.max(0, (e.clientY - box.top) / box.height)),
  };
}

function diPoligon(points, p) {
  let diDalam = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i];
    const [xj, yj] = points[j];
    if (
      yi > p.y !== yj > p.y &&
      p.x < ((xj - xi) * (p.y - yi)) / (yj - yi) + xi
    ) {
      diDalam = !diDalam;
    }
  }
  return diDalam;
}

function urutanZona() {
  const semua = [];
  for (const jenis of ["warning", "critical"]) {
    (draft[jenis] || []).forEach((zona, index) =>
      semua.push({ jenis, index, zona, kunci: `${jenis}:${index}` })
    );
  }
  const kunci = `${selected.jenis}:${selected.index}`;
  return [
    ...semua.filter((item) => item.kunci === kunci),
    ...semua.filter((item) => item.kunci !== kunci),
  ];
}

$("#zoneCanvas").addEventListener("pointerdown", (e) => {
  if (!draft) return;
  const p = posisiPointer(e);
  const semua = urutanZona();
  let target = null;
  let sudut = -1;

  for (const item of semua) {
    const indeks = pointsOf(item.zona).findIndex(
      ([x, y]) => Math.hypot(x - p.x, y - p.y) < 0.04
    );
    if (indeks >= 0) {
      target = item;
      sudut = indeks;
      break;
    }
  }

  if (target) {
    if (target.jenis !== selected.jenis || target.index !== selected.index) {
      pilihZona(target.jenis, target.index);
    }
    drag = { jenis: target.jenis, index: target.index, mode: "sudut", sudut };
  } else {
    target = semua.find((item) => diPoligon(pointsOf(item.zona), p));
    if (!target) return;
    if (target.jenis !== selected.jenis || target.index !== selected.index) {
      pilihZona(target.jenis, target.index);
    }
    drag = {
      jenis: target.jenis,
      index: target.index,
      mode: "pindah",
      mulai: p,
      awal: pointsOf(target.zona).map((q) => [q[0], q[1]]),
    };
  }
  $("#zoneCanvas").setPointerCapture(e.pointerId);
});

$("#zoneCanvas").addEventListener("pointermove", (e) => {
  if (!drag || !draft) return;
  const p = posisiPointer(e);
  const zona = draft[drag.jenis]?.[drag.index];
  if (!zona) return;

  if (drag.mode === "sudut") {
    zona.points[drag.sudut] = [
      Math.min(1, Math.max(0, p.x)),
      Math.min(1, Math.max(0, p.y)),
    ];
  } else {
    const dx = p.x - drag.mulai.x;
    const dy = p.y - drag.mulai.y;
    zona.points = drag.awal.map(([x, y]) => [
      Math.min(1, Math.max(0, x + dx)),
      Math.min(1, Math.max(0, y + dy)),
    ]);
  }
  sinkronBBox(zona);
  renderZoneInputsRefresh();
});

["pointerup", "pointercancel"].forEach((evt) =>
  $("#zoneCanvas").addEventListener(evt, () => {
    drag = null;
  })
);

$$(".seg").forEach((b) => b.addEventListener("click", () => pilihZona(b.dataset.zona)));
$$(".tab").forEach((b) =>
  b.addEventListener("click", () => {
    $$(".tab").forEach((t) => t.classList.toggle("active", t === b));
    const pratinjau = b.dataset.tab === "preview";
    $("#zoneCanvas").style.pointerEvents = pratinjau ? "none" : "auto";
    $("#zoneHint").textContent = pratinjau
      ? "Pratinjau hasil deteksi memakai zona aktif. Kembali ke Pengaturan Zona untuk menyunting."
      : "Geser polygon untuk memindah. Tarik titik sudut untuk mengubah ukuran.";
  })
);

$("#btnModePilih").addEventListener("click", () => setMode("move"));
$("#btnResize").addEventListener("click", () => setMode("resize"));

function zonaBaru(jenis) {
  const sumber =
    jenis === "warning" ? DEFAULT_ZONES.warning : DEFAULT_ZONES.critical;
  const offset = (draft[jenis]?.length || 0) * 0.04;
  return bentukZona({
    x: Math.min(0.8, sumber.x + offset),
    y: Math.min(0.6, sumber.y + offset),
    w: sumber.w,
    h: sumber.h,
  });
}

function tambahZona(jenis) {
  if (!draft) return;
  if (!Array.isArray(draft[jenis])) draft[jenis] = [];
  draft[jenis].push(zonaBaru(jenis));
  pilihZona(jenis, draft[jenis].length - 1);
  renderZoneInfo();
  notify(
    jenis === "warning"
      ? "Kotak kuning ditambahkan."
      : "Kotak merah ditambahkan."
  );
}

function hapusZona() {
  const daftar = draft?.[selected.jenis];
  if (!daftar || daftar.length <= 1) {
    notify("Minimal satu kotak per warna harus ada.");
    return;
  }
  daftar.splice(selected.index, 1);
  pilihZona(selected.jenis, Math.min(selected.index, daftar.length - 1));
  renderZoneInfo();
  notify("Kotak dihapus.");
}

$("#btnAddWarning").addEventListener("click", () => tambahZona("warning"));
$("#btnAddCritical").addEventListener("click", () => tambahZona("critical"));
$("#btnDeleteZone").addEventListener("click", hapusZona);

$("#btnReset").addEventListener("click", () => {
  draft = {
    warning: [bentukZona(DEFAULT_ZONES.warning)],
    critical: [bentukZona(DEFAULT_ZONES.critical)],
  };
  selected = { jenis: "warning", index: 0 };
  renderZoneInputs();
  renderZoneInfo();
  drawZones();
  notify("Zona dikembalikan ke nilai awal. Klik Terapkan & Simpan.");
});

async function refreshZones() {
  try {
    zonesData = await api("/api/zones");
    draft = {
      warning: daftarZona(zonesData.warning),
      critical: daftarZona(zonesData.critical),
    };
    if (!draft.warning.length) {
      draft.warning = [bentukZona(DEFAULT_ZONES.warning)];
    }
    if (!draft.critical.length) {
      draft.critical = [bentukZona(DEFAULT_ZONES.critical)];
    }
    selected = { jenis: "warning", index: 0 };
    renderZoneInputs();
    renderZoneInfo();
    drawZones();
  } catch (err) {
    console.error("Gagal memuat zona", err);
  }
}

async function simpanZona(apply) {
  try {
    zonesData = await post("/api/zones", {
      warning: draft.warning,
      critical: draft.critical,
      admin: "Administrator",
      apply,
    });
    draft = {
      warning: daftarZona(zonesData.warning),
      critical: daftarZona(zonesData.critical),
    };
    renderZoneInputs();
    renderZoneInfo();
    drawZones();
    notify(apply ? `Zona diterapkan · ${zonesData.version}` : "Draft tersimpan.");
    refreshState();
  } catch (err) {
    notify("Gagal menyimpan zona.");
    console.error(err);
  }
}

$("#btnDraft").addEventListener("click", () => simpanZona(false));
$("#btnApply").addEventListener("click", () => simpanZona(true));
$("#btnPrevious").addEventListener("click", async () => {
  try {
    zonesData = await post("/api/zones/previous");
    draft = {
      warning: daftarZona(zonesData.warning),
      critical: daftarZona(zonesData.critical),
    };
    selected = { jenis: "warning", index: 0 };
    renderZoneInputs();
    renderZoneInfo();
    drawZones();
    notify(`Kembali ke ${zonesData.version}`);
  } catch (err) {
    notify("Belum ada versi sebelumnya.");
  }
});
window.addEventListener("resize", drawZones);

/* ------------------------------------------------------------------ */
/* Kontrol monitoring                                                 */
/* ------------------------------------------------------------------ */
$("#btnGate").addEventListener("click", async () => {
  const closed = stateData?.palang !== "TERTUTUP";
  await post("/api/gate", { closed });
  refreshState();
});
$("#btnMode").addEventListener("click", async () => {
  const mode = stateData?.mode === "STANDBY" ? "AKTIF" : "STANDBY";
  await post("/api/mode", { mode });
  refreshState();
});
$("#btnRec").addEventListener("click", async () => {
  await post("/api/rec", { active: !stateData?.recording });
  refreshState();
});
$("#btnScreenshot").addEventListener("click", async () => {
  const hasil = await post("/api/screenshot");
  notify(hasil.path ? `Screenshot: ${hasil.path}` : "Frame belum tersedia.");
});
$("#btnFullscreen").addEventListener("click", () => {
  const wrap = $("#cameraWrap");
  if (document.fullscreenElement) document.exitFullscreen();
  else wrap.requestFullscreen?.();
});

/* ------------------------------------------------------------------ */
/* Start                                                              */
/* ------------------------------------------------------------------ */
updateClock();
setInterval(updateClock, 1000);
refreshState();
setInterval(refreshState, 2000);
setInterval(() => {
  if (currentPage === "statistics") refreshStats();
}, 10000);

if (window.RAILWAY_DESKTOP !== true && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/static/sw.js").catch(() => {});
}
