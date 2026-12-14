/* Dựng Clip UI. Talks to Python via window.pywebview.api (returns promises). */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const call = (name, ...a) => window.pywebview.api[name](...a);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const fmtT = t => { t = Math.max(0, t || 0); const m = Math.floor(t / 60); return `${m}:${(t - m * 60).toFixed(2).padStart(5, "0")}`; };

const app = {
  S: null, step: "files", clip: null, music: null, board: [], scenes: [], looks: {}, busyCb: null,

  async boot() {
    $("#btnNew").onclick = () => this.newProject();
    $("#newName").onkeydown = e => { if (e.key === "Enter") this.newProject(); };
    $("#btnHome").onclick = () => this.home();
    $("#btnPick").onclick = async () => this.setState((await call("pick_files")).state);
    $$("#stepList li").forEach(li => li.onclick = () => this.go(li.dataset.step));
    $$("[data-go]").forEach(b => b.onclick = () => this.go(b.dataset.go));
    $("#busyCancel").onclick = () => call("cancel");
    ["dragenter", "dragover"].forEach(ev => document.addEventListener(ev, e => { e.preventDefault(); document.body.classList.add("dragging"); }));
    ["dragleave", "drop"].forEach(ev => document.addEventListener(ev, e => { if (ev === "drop" || !e.relatedTarget) document.body.classList.remove("dragging"); }));
    document.addEventListener("drop", e => e.preventDefault());
    this.bindStyle(); this.bindPlayer(); this.bindBoard(); this.bindLook(); this.bindText(); this.bindExport(); this.bindBox();
    this.home();
    setInterval(() => this.pollProxies(), 1500);
  },

  toast(msg, err = false) {
    const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : "");
    clearTimeout(this._tt); this._tt = setTimeout(() => t.classList.add("hidden"), err ? 6000 : 2600);
  },

  /* ---------------- home ---------------- */
  async home() {
    $("#home").classList.remove("hidden"); $("#editor").classList.add("hidden");
    const ps = await call("list_projects");
    $("#projects").innerHTML = ps.length ? ps.map(p => `<div class="proj" data-dir="${esc(p.dir)}"><div><b>${esc(p.name)}</b><div class="meta">${p.moments} khoảnh khắc · ${esc(p.style || "")}</div></div><div class="meta">${esc(p.when)}</div></div>`).join("")
      : `<p class="hint">Chưa có dự án nào.</p>`;
    $$(".proj").forEach(el => el.onclick = async () => this.open(await call("open_project", el.dataset.dir)));
  },
  async newProject() { this.open(await call("new_project", $("#newName").value)); },
  open(state) {
    this.setState(state); this.clip = null; this.board = [];
    $("#home").classList.add("hidden"); $("#editor").classList.remove("hidden");
    this.go(state.files.length ? (state.moments.length ? "moments" : "style") : "files");
  },
  onDropped(res) {
    document.body.classList.remove("dragging");
    this.setState(res.state);
    if (res.skipped && res.skipped.length) this.toast("Bỏ qua: " + res.skipped.join(", "), true);
    else if (res.added) this.toast(`Đã thêm ${res.added} file`);
    if (this.step === "moments") this.renderMoments();
    if (this.step === "look") { this.loadLuts(); this.applyLook(); }
  },

  setState(s) {
    if (!s || s.error) { if (s && s.error) this.toast(s.error, true); return; }
    if (s.state) s = s.state;
    this.S = s; $("#pName").textContent = s.name;
    this.renderFiles(); this.renderStyle(); this.renderTray(); this.renderOutputs();
  },

  go(step) {
    const S = this.S;
    if (step !== "files" && !S.files.length) return this.toast("Thêm video trước đã nhé.", true);
    if (step === "moments") step = "board";  // manual picking was retired: the template replaces it
    if (["board", "look", "text", "export"].includes(step) && !S.music) return this.toast("Thêm 1 file nhạc trước đã nhé.", true);
    if (["look", "text", "export"].includes(step) && !S.locked) return this.toast("Chốt cảnh ở bước 3 trước đã nhé.", true);
    this.step = step;
    $$(".pane").forEach(p => p.classList.add("hidden"));
    $("#pane-" + step).classList.remove("hidden");
    $$("#stepList li").forEach(li => li.classList.toggle("on", li.dataset.step === step));
    const order = ["files", "style", "board", "look", "text", "export"];
    $$("#stepList li").forEach(li => li.classList.toggle("done", order.indexOf(li.dataset.step) < order.indexOf(step)));
    if (step === "style") this.loadMusic();
    if (step === "moments") this.renderMoments();
    if (step === "board") {
      if (!S.has_spec) { this.scenes = []; this.board = []; }  // style changed: old tiles are gone
      else if (!this.scenes || !this.scenes.length) { this.scenes = S.scenes || []; this.board = S.storyboard || []; }
      this.renderBoard();
    }
    if (step === "look") this.loadLooks();
    if (step === "text") this.renderText();
    if (step === "export") {
      this.renderOutputs();
      const r = $(`input[name=res][value="${this.S.res || 1080}"]`); if (r) r.checked = true;
      this.resWarn();
    }
  },

  /* ---------------- 1 files ---------------- */
  renderFiles() {
    const S = this.S;
    $("#vCount").textContent = S.files.length ? `(${S.files.length})` : "";
    $("#fileGrid").innerHTML = S.files.map(f => {
      const i = f.info || {};
      return `<div class="fcard"><img src="${f.thumb || ""}"><button class="x" data-rm="${esc(f.name)}">✕</button>
        <div class="fi"><b title="${esc(f.file)}">${esc(f.file)}</b><span>${i.dur ? i.dur.toFixed(0) + "s" : ""}</span></div>
        <div class="fi"><span>${i.w ? (i.w > i.h ? "Ngang" : "Dọc") + " " + i.w + "×" + i.h : ""}${i.hdr ? " · HDR" : ""}</span>${this.badge(f.name)}</div></div>`;
    }).join("") || `<p class="hint">Chưa có video.</p>`;
    $$("[data-rm]").forEach(b => b.onclick = async () => this.setState(await call("remove_file", b.dataset.rm)));
    const m = S.music;
    $("#musicCard").className = "music-card" + (m ? "" : " empty");
    $("#musicCard").innerHTML = m ? `<b>♪ ${esc(m.file)}</b><audio controls src="${m.url}"></audio>
      <div class="row"><button class="ghost small" id="rmMusic">Bỏ nhạc này</button></div>` : "Chưa có nhạc — kéo 1 file mp3 vào";
    if (m) $("#rmMusic").onclick = async () => this.setState(await call("remove_file", "__music__"));
  },
  badge(name) {
    const st = (this.proxies || {})[name] || "chờ";
    const cls = st === "xong" ? "ok" : st === "lỗi" ? "bad" : "work";
    const txt = st === "xong" ? "sẵn sàng" : st === "lỗi" ? "lỗi" : st === "đang làm" ? "đang chuẩn bị…" : "chờ chuẩn bị";
    return `<span class="badge ${cls}">${txt}</span>`;
  },
  async pollProxies() {
    if (!this.S || $("#editor").classList.contains("hidden")) return;
    const p = await call("proxy_status");
    const changed = JSON.stringify(p) !== JSON.stringify(this.proxies);
    this.proxies = p;
    if (changed && this.step === "files") this.renderFiles();
  },

  /* ---------------- 2 style + music ---------------- */
  bindStyle() {
    $("#fmt").onchange = async e => this.setState(await call("set_style", null, e.target.value, null));
    $("#len").oninput = e => $("#lenVal").textContent = e.target.value;
    $("#len").onchange = async e => { this.setState(await call("set_style", null, null, +e.target.value)); this.loadMusic(); };
  },
  renderStyle() {
    const S = this.S;
    $("#styleCards").innerHTML = Object.entries(S.styles).map(([id, s]) =>
      `<div class="scard ${S.style === id ? "on" : ""}" data-style="${id}"><h4>${esc(s.name)}</h4><p>${esc(s.desc)}</p></div>`).join("");
    $$(".scard").forEach(c => c.onclick = async () => { this.setState(await call("set_style", c.dataset.style, null, null)); this.loadMusic(); });
    $("#fmt").value = S.fmt; $("#len").value = S.target_s; $("#lenVal").textContent = Math.round(S.target_s);
  },
  async loadMusic() {
    if (!this.S.music) { $("#musicBox").innerHTML = `<p class="hint">Chưa có nhạc. Quay lại bước 1 để thêm.</p>`; return; }
    $("#musicBox").innerHTML = `<p class="hint">Đang nghe nhạc để tìm nhịp & điểm drop…</p>`;
    const r = await call("music_view");
    if (r.error) return this.toast(r.error, true);
    this.music = r; this.renderMusic();
  },
  renderMusic() {
    const m = this.music, S = this.S;
    const pct = t => (100 * t / m.dur).toFixed(2) + "%";
    $("#musicBox").innerHTML = `
      <div class="mb-row">
        <div class="stat"><span>Nhịp</span><b>${m.bpm} BPM</b></div>
        <div class="stat"><span>Điểm drop</span><b>${fmtT(m.drop_t)}</b></div>
        <div class="stat"><span>Đoạn dùng</span><b>${fmtT(m.start_t)} → ${fmtT(m.end_t)}</b></div>
        <div class="stat"><span>Nên chọn</span><b>~${m.need.good} khoảnh khắc</b></div>
      </div>
      <div class="wave" id="wave"><div class="seg" style="left:${pct(m.start_t)};width:${pct(m.end_t - m.start_t)}"></div>
        <div class="drop-m" style="left:${pct(m.drop_t)}"></div><div class="lbl" style="left:${pct(m.drop_t)}">drop</div></div>
      <div class="row">
        <button class="ghost small" data-mv="-4">◀ 1 ô nhịp</button><button class="ghost small" data-mv="-1">◀ 1 nhịp</button>
        <button class="ghost small" data-mv="1">1 nhịp ▶</button><button class="ghost small" data-mv="4">1 ô nhịp ▶</button>
        <button class="primary small" id="hearDrop">▶ Nghe đoạn drop</button><button class="ghost small" id="hearStop">■</button>
        <span class="hint small">Bấm vào dải sóng để đặt điểm drop ở chỗ khác. Đoạn trước drop là phần dồn nhạc (intro/tiêu đề).</span>
      </div>`;
    $$("[data-mv]").forEach(b => b.onclick = async () => { this.music = await call("move_drop", +b.dataset.mv); this.renderMusic(); });
    $("#wave").onclick = async e => { const r = e.currentTarget.getBoundingClientRect(); this.music = await call("set_drop_time", (e.clientX - r.left) / r.width * m.dur); this.renderMusic(); };
    if (!this.audio) this.audio = new Audio();
    if (this.audio.src.indexOf(S.music.url) < 0) this.audio.src = S.music.url;
    $("#hearDrop").onclick = () => { this.audio.currentTime = Math.max(0, m.drop_t - 6); this.audio.play(); };
    $("#hearStop").onclick = () => this.audio.pause();
  },

  /* ---------------- 3 moments ---------------- */
  bindPlayer() {
    const v = $("#vid");
    const step = d => { v.pause(); v.currentTime = Math.max(0, Math.min(v.duration || 0, v.currentTime + d)); };
    $("#bPlay").onclick = () => v.paused ? v.play() : v.pause();
    $("#bBack1").onclick = () => step(-1); $("#bFwd1").onclick = () => step(1);
    $("#bBackF").onclick = () => step(-1 / 30); $("#bFwdF").onclick = () => step(1 / 30);
    $("#bAdd").onclick = () => this.addMoment();
    $("#bIn").onclick = () => this.setMark("in");
    $("#bOut").onclick = () => this.setMark("out");
    v.onplay = v.onpause = () => $("#bPlay").textContent = v.paused ? "▶" : "❚❚";
    v.ontimeupdate = () => this.drawScrub();
    v.onloadedmetadata = () => { if (this._seekTo != null) { v.currentTime = this._seekTo; this._seekTo = null; } this.drawScrub(); };
    const sc = $("#scrub");
    // click anywhere = jump there; drag = scrub. The head follows the pointer at once,
    // even while the video is still seeking (timeupdate would otherwise pull it back).
    const seek = e => {
      if (!v.duration) return;
      const r = sc.getBoundingClientRect();
      this._seekT = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * v.duration;
      v.currentTime = this._seekT; this.drawScrub();
    };
    v.onseeked = () => { if (!v.seeking) { this._seekT = null; this.drawScrub(); } };
    sc.onpointerdown = e => {
      e.preventDefault(); v.pause(); seek(e);
      const mm = ev => seek(ev);
      const mu = () => { removeEventListener("pointermove", mm); removeEventListener("pointerup", mu); };
      addEventListener("pointermove", mm); addEventListener("pointerup", mu);
    };
    document.addEventListener("keydown", e => {
      if (this.step !== "moments" || e.target.tagName === "INPUT" || !$("#boxModal").classList.contains("hidden")) return;
      if (e.code === "Space") { e.preventDefault(); $("#bPlay").click(); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); step(e.shiftKey ? -1 : -1 / 30); }
      else if (e.key === "ArrowRight") { e.preventDefault(); step(e.shiftKey ? 1 : 1 / 30); }
      else if (e.key.toLowerCase() === "i") { e.preventDefault(); this.setMark("in"); }
      else if (e.key.toLowerCase() === "o") { e.preventDefault(); this.setMark("out"); }
      else if (e.key === "Enter" || e.key.toLowerCase() === "m") { e.preventDefault(); this.addMoment(); }
      else if (e.key === "Escape") { this.mIn = this.mOut = null; this.drawScrub(); }
    });
  },
  renderMoments() {
    const S = this.S;
    if (!this.clip || !S.files.find(f => f.name === this.clip)) this.clip = S.files[0] && S.files[0].name;
    const cnt = n => S.moments.filter(m => m.src === n).length;
    $("#clipTabs").innerHTML = S.files.map(f => `<div class="ctab ${f.name === this.clip ? "on" : ""}" data-clip="${esc(f.name)}" title="${esc(f.file)}">
      <img src="${f.thumb || ""}"><span>${esc(f.file.slice(-12))}</span>${cnt(f.name) ? `<i>${cnt(f.name)}</i>` : ""}</div>`).join("");
    $$(".ctab").forEach(t => t.onclick = () => { this.clip = t.dataset.clip; this.mIn = this.mOut = null; this.renderMoments(); });
    const f = S.files.find(x => x.name === this.clip);
    const v = $("#vid");
    if (f && (v.dataset.clip !== f.name || v.dataset.url !== f.url)) {
      if (v.dataset.clip === f.name && v.currentTime) this._seekTo = v.currentTime;
      v.dataset.clip = f.name; v.dataset.url = f.url; v.src = f.url; this._seekT = null;
    }
    this.renderTray(); this.drawScrub();
  },
  drawScrub() {
    const v = $("#vid"), d = v.duration || 0;
    const now = this._seekT != null ? this._seekT : v.currentTime;
    const p = d ? now / d : 0;
    $("#scrubHead").style.left = (p * 100) + "%"; $("#scrubFill").style.width = (p * 100) + "%";
    $("#tc").textContent = fmtT(now) + (d ? " / " + fmtT(d) : "");
    if (!this.S) return;
    const pc = t => (100 * t / d) + "%";
    // segments already taken from this clip: faint numbered bars
    const segKey = d + "|" + this.clip + "|" + this.S.moments.map(m => m.id + ":" + m.t + ":" + (m.t_end || "")).join(",");
    if (segKey !== this._segKey) { this._segKey = segKey;
    $("#segs").innerHTML = d ? this.S.moments.map((m, i) => m.src !== this.clip ? "" :
      `<div class="seg-bar" data-seg="${m.id}" style="left:${pc(m.t)};width:${pc(Math.max(0.05, (m.t_end || m.t + 0.6) - m.t))}" title="Đoạn ${i + 1}: ${fmtT(m.t)} – ${fmtT(m.t_end || m.t)}"><span>${i + 1}</span></div>`).join("") : "";
    }
    // the pair being set: only two yellow marks
    let h = "";
    if (d && this.mIn != null && this.mOut != null) h += `<div class="sel" style="left:${pc(this.mIn)};width:${pc(this.mOut - this.mIn)}"></div>`;
    if (d && this.mIn != null) h += `<div class="mk in" style="left:${pc(this.mIn)}"></div>`;
    if (d && this.mOut != null) h += `<div class="mk out" style="left:${pc(this.mOut)}"></div>`;
    $("#marks").innerHTML = h;
    $("#selInfo").textContent = this.mIn != null && this.mOut != null ? (this.mOut - this.mIn).toFixed(1) + "s" : (this.mIn != null ? "đầu ✓" : "");
  },
  setMark(which) {
    const v = $("#vid");
    if (!v.duration) return;
    v.pause();
    const t = v.currentTime;
    if (which === "in") { this.mIn = t; if (this.mOut != null && this.mOut <= t + 0.1) this.mOut = null; }
    else { this.mOut = t; if (this.mIn == null || this.mIn >= t - 0.1) { this.mIn = this.mIn != null && this.mIn < t ? this.mIn : Math.max(0, t - 1.5); } }
    this.drawScrub();
  },
  async addMoment() {
    const v = $("#vid");
    if (!this.clip || !v.duration) return;
    v.pause();
    if (this.mIn == null) return this.toast("Đặt ⟦ Điểm đầu (phím I) và Điểm cuối ⟧ (phím O) trước đã nhé.", true);
    let a = this.mIn, b = this.mOut;
    if (b == null) b = v.currentTime > a + 0.2 ? v.currentTime : Math.min(v.duration, a + 1.5);
    const r = await call("add_moment", this.clip, a, b);
    if (r.error) return this.toast(r.error, true);
    this.mIn = this.mOut = null;
    this.setState(r); this.renderMoments();
    const m = r.moments[r.moments.length - 1];
    this.toast(`Đã lấy đoạn ${(b - a).toFixed(1)}s · ` + (m.kind === "person" ? "có người → sẽ tách nền" : "cảnh view (không thấy mặt — bấm đúp thẻ để đổi)"));
  },
  renderTray() {
    const S = this.S;
    if (!S) return;
    $("#moCount").textContent = `(${S.moments.length} · ${S.moments.filter(m => m.kind === "person").length} có người)`;
    $("#moNeed").textContent = this.music ? `Nên lấy khoảng ${this.music.need.good} đoạn (ít nhất ${this.music.need.people} đoạn có người)` : "";
    const tray = $("#tray");
    tray.innerHTML = S.moments.length ? S.moments.map((m, i) => `<div class="mcard" draggable="true" data-id="${m.id}">
      <img src="${m.thumb}"><span class="num">${i + 1}</span><button class="del" data-del="${m.id}">✕</button>
      <div class="mi"><span class="kind ${m.kind}" data-kind="${m.id}">${m.kind === "person" ? "👤 người" : "🏞 view"}</span><span>${m.t_end ? (m.t_end - m.t).toFixed(1) + "s" : fmtT(m.t)}</span></div></div>`).join("")
      : `<div class="empty">Chưa lấy đoạn nào — đặt ⟦ điểm đầu (I) và điểm cuối ⟧ (O) trên video rồi bấm “＋ Lấy đoạn này”.</div>`;
    $$(".mcard", tray).forEach(c => {
      c.onclick = e => { if (e.target.closest("[data-del],[data-kind]")) return; const m = S.moments.find(x => x.id === c.dataset.id); this.jump(m); };
      c.ondblclick = () => this.openBox(c.dataset.id);
      c.ondragstart = e => { this._drag = c.dataset.id; c.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; };
      c.ondragend = () => { c.classList.remove("drag"); $$(".mcard").forEach(x => x.classList.remove("over")); };
      c.ondragover = e => { if (!this._drag) return; e.preventDefault(); e.stopPropagation(); c.classList.add("over"); };
      c.ondragleave = () => c.classList.remove("over");
      c.ondrop = async e => {
        e.preventDefault(); e.stopPropagation();
        const ids = S.moments.map(m => m.id), from = ids.indexOf(this._drag), to = ids.indexOf(c.dataset.id);
        this._drag = null;
        if (from < 0 || to < 0 || from === to) return;
        ids.splice(to, 0, ids.splice(from, 1)[0]);
        this.setState(await call("reorder_moments", ids));
      };
    });
    $$("[data-del]", tray).forEach(b => b.onclick = async () => { this.setState(await call("delete_moment", b.dataset.del)); this.drawScrub(); });
    $$("[data-kind]", tray).forEach(b => b.onclick = async () => {
      const m = S.moments.find(x => x.id === b.dataset.kind);
      this.setState(await call("update_moment", m.id, {kind: m.kind === "person" ? "view" : "person"}));
    });
  },
  jump(m) {
    if (!m) return;
    const v = $("#vid");
    if (this.clip !== m.src) { this.clip = m.src; this._seekTo = m.t; this.renderMoments(); }
    else v.currentTime = m.t;
  },

  /* box editor */
  bindBox() {
    const st = $("#boxStage"), rect = $("#boxRect");
    let start = null;
    const rel = e => { const r = $("#boxImg").getBoundingClientRect(); return [Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), Math.max(0, Math.min(1, (e.clientY - r.top) / r.height))]; };
    st.onmousedown = e => { e.preventDefault(); start = rel(e); this._box = [start[0], start[1], start[0], start[1]]; this.drawBox(); };
    addEventListener("mousemove", e => { if (!start) return; const p = rel(e); this._box = [Math.min(start[0], p[0]), Math.min(start[1], p[1]), Math.max(start[0], p[0]), Math.max(start[1], p[1])]; this.drawBox(); });
    addEventListener("mouseup", () => { start = null; });
    $("#boxCancel").onclick = () => $("#boxModal").classList.add("hidden");
    $("#boxFull").onclick = () => { this._box = null; this.drawBox(); };
    $("#boxAuto").onclick = () => { const m = this.S.moments.find(x => x.id === this._boxId); this._box = m.auto_box; this.drawBox(); };
    $("#boxSave").onclick = async () => {
      const kind = $("input[name=kind]:checked").value;
      let b = this._box;
      if (b && (b[2] - b[0] < 0.03 || b[3] - b[1] < 0.03)) b = null;
      this.setState(await call("update_moment", this._boxId, {kind, box: b ? b.map(x => +x.toFixed(3)) : null}));
      $("#boxModal").classList.add("hidden");
    };
  },
  async openBox(id) {
    const m = this.S.moments.find(x => x.id === id);
    this._boxId = id; this._box = m.box ? [...m.box] : null;
    $("#boxImg").src = await call("moment_frame", id);
    $$("input[name=kind]").forEach(r => r.checked = r.value === m.kind);
    $("#boxModal").classList.remove("hidden");
    $("#boxImg").onload = () => this.drawBox();
    this.drawBox();
  },
  drawBox() {
    const b = this._box || [0, 0, 1, 1], r = $("#boxRect");
    r.style.left = b[0] * 100 + "%"; r.style.top = b[1] * 100 + "%";
    r.style.width = (b[2] - b[0]) * 100 + "%"; r.style.height = (b[3] - b[1]) * 100 + "%";
  },

  /* ---------------- 3 template + storyboard ---------------- */
  bindBoard() {
    $("#btnPlan").onclick = () => this.plan();
    $("#btnDraft").onclick = () => {
      if (!this.board.length || !this.S.has_spec) return this.toast("Bấm “Dựng video mẫu” trước nhé.", true);
      this.runTask("render", ["draft"], () => this.toast("Bản nháp đã mở để xem."));
    };
    $("#btnLock").onclick = async () => {
      if (!this.board.length) return this.toast("Bấm “Dựng video mẫu” trước nhé.", true);
      this.setState(await call("lock_scenes", true)); this.go("look");
    };
    this.bindTileEditor();
  },
  renderBoard() {
    const portrait = ((this.S.fmt_real || this.S.fmt) === "1080x1920");
    this.scenes = this.scenes || [];
    $("#board").innerHTML = this.scenes.map((s, i) => `<div class="sb ${portrait ? "portrait" : ""} ${this.board[i] ? "" : "ph"}" data-tile="${i}">
      <img src="${this.board[i] || ""}"><span class="n-badge">${i + 1}</span><span class="edit-badge">✎ bấm để đổi</span>
      <div class="si"><b>${esc(s.label)}</b><span>${s.beats} nhịp${s.tr ? " · " + esc(s.tr) : ""}</span></div></div>`).join("")
      || `<p class="hint">Bấm “✨ Dựng video mẫu”. Lần đầu app phải xem hết footage và tách nền từng cảnh, mất vài phút.</p>`;
    $$("[data-tile]").forEach(el => el.onclick = () => this.openTile(+el.dataset.tile));
    if (this.scenes.length) $("#planInfo").textContent = `${this.scenes.length} cảnh · bấm vào ô để đổi`;
  },
  plan() {
    const go = () => this.runTask("auto_plan", [], res => {
      this.scenes = res.scenes; this.board = res.frames; this.music = res.music;
      this.S.locked = false; this.renderBoard();
      this.toast("Xong video mẫu! Bấm vào ô nào để đổi ô đó.");
    });
    if (this.scenes && this.scenes.length && !confirmBox("Dựng lại video mẫu từ đầu? Những ô m đã sửa sẽ mất.")) return;
    go();
  },

  /* ---- tile editor: click a storyboard tile, change what is in it */
  bindTileEditor() {
    const v = $("#scVid"), sc = $("#scScrub");
    $("#scClose").onclick = $("#scCancel").onclick = () => this.closeTile();
    $("#scSave").onclick = () => this.saveTile();
    $("#scPlay").onclick = () => this.tilePlay();
    $("#scBack").onclick = () => this.tileNudge(-1 / 30);
    $("#scFwd").onclick = () => this.tileNudge(1 / 30);
    v.ontimeupdate = () => {
      const t = this.T; if (!t) return;
      const sl = t.cur();
      $("#scTc").textContent = fmtT(v.currentTime) + (v.duration ? " / " + fmtT(v.duration) : "");
      if (t.playing && sl.mode === "range" && v.currentTime >= sl.in + sl.dur) { v.currentTime = sl.in; }
    };
    v.onloadedmetadata = () => { this.tileClamp(); this.tileDraw(); this.tileStrip(); v.currentTime = this.T.cur().in; };
    // drag the window (range) or the marker (point); click = jump there
    sc.onpointerdown = e => {
      if (!this.T || !v.duration) return;
      e.preventDefault(); v.pause(); this.T.playing = false;
      const sl = this.T.cur(), r = sc.getBoundingClientRect();
      const at = x => Math.max(0, Math.min(1, (x - r.left) / r.width)) * v.duration;
      const onWin = e.target.closest("#scWin") && sl.mode === "range";
      const grab = onWin ? at(e.clientX) - sl.in : (sl.mode === "range" ? sl.dur / 2 : 0);
      const move = ev => { sl.in = at(ev.clientX) - grab; this.tileClamp(); sl.changed = true; v.currentTime = sl.in; this.tileDraw(); this.tileSlots(); };
      move(e);
      const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); this.tileSlotThumb(); };
      addEventListener("pointermove", move); addEventListener("pointerup", up);
    };
    document.addEventListener("keydown", e => {
      if ($("#scModal").classList.contains("hidden")) return;
      if (e.key === "Escape") this.closeTile();
      else if (e.key === "ArrowLeft") { e.preventDefault(); this.tileNudge(e.shiftKey ? -1 : -1 / 30); }
      else if (e.key === "ArrowRight") { e.preventDefault(); this.tileNudge(e.shiftKey ? 1 : 1 / 30); }
      else if (e.code === "Space") { e.preventDefault(); this.tilePlay(); }
      else if (e.key === "Enter") { e.preventDefault(); this.saveTile(); }
    });
  },
  async openTile(i) {
    const d = await call("scene_detail", i);
    if (d.error) return this.toast(d.error, true);
    d.slots.forEach(sl => { sl.orig = {src: sl.src, in: sl.in}; });
    this.T = {d, k: 0, playing: false, cur() { return this.d.slots[this.k]; }};
    $("#scTitle").textContent = `Ô ${i + 1} · ${d.label}`;
    const n = d.slots.filter(s => s.mode === "point").length, rng = d.slots.find(s => s.mode === "range");
    $("#scSub").textContent = (rng ? `Cảnh dài ${rng.dur.toFixed(2)}s — kéo khung vàng tới đoạn m ưng.` : "")
      + (n ? ` ${n} ảnh — bấm từng ảnh ở trên rồi chọn khoảnh khắc cho ảnh đó.` : "");
    $("#scModal").classList.remove("hidden");
    this.tileSlots(); this.tileSelect(0);
  },
  closeTile() { $("#scVid").pause(); $("#scModal").classList.add("hidden"); this.T = null; },
  tileSlots() {
    const T = this.T, d = T.d, portrait = (this.S.fmt_real || this.S.fmt) === "1080x1920";
    if (d.slots.length < 2) { $("#scSlots").innerHTML = ""; return; }
    $("#scSlots").innerHTML = d.slots.map((sl, k) => `<div class="sc-slot ${portrait ? "portrait" : ""} ${k === T.k ? "on" : ""} ${sl.changed ? "changed" : ""}" data-slot="${k}">
      <img src="${sl.url.replace("/m/", "/fr/")}?t=${(sl.in + (sl.mode === "range" ? Math.min(0.2, sl.dur / 2) : 0)).toFixed(2)}&w=240"><span>${esc(sl.label)}</span></div>`).join("");
    $$("[data-slot]").forEach(el => el.onclick = () => this.tileSelect(+el.dataset.slot));
  },
  tileSlotThumb() { this.tileSlots(); },
  tileSelect(k) {
    const T = this.T; T.k = k; T.playing = false;
    const sl = T.cur();
    $("#scClips").innerHTML = T.d.files.map(f => `<div class="sc-clip ${f.name === sl.src ? "on" : ""}" data-clip="${esc(f.name)}" title="${esc(f.file)}">
      <img src="${f.thumb || ""}"><span>${esc(f.file.slice(-14))} · ${f.dur ? f.dur.toFixed(0) + "s" : ""}</span></div>`).join("");
    $$("[data-clip]").forEach(el => el.onclick = () => this.tileClip(el.dataset.clip));
    $("#scHint").textContent = sl.mode === "range"
      ? "Kéo khung vàng (hoặc bấm vào chỗ khác trên thanh) để chọn đoạn. ←/→ dịch từng khung · Space phát đoạn · Enter lưu."
      : "Bấm/kéo trên thanh để chọn đúng khoảnh khắc cho ảnh này. ←/→ dịch từng khung · Enter lưu.";
    this.tileLoad();
    this.tileSlots();
  },
  tileClip(name) {
    const sl = this.T.cur(), f = this.T.d.files.find(x => x.name === name);
    if (sl.src === name) return;
    sl.src = name; sl.url = f.url; sl.in = Math.min(sl.in, Math.max(0, (f.dur || 1) - (sl.dur || 0.1))); sl.changed = true;
    $$("[data-clip]").forEach(el => el.classList.toggle("on", el.dataset.clip === name));
    this.tileLoad(); this.tileSlots();
  },
  tileLoad() {
    const v = $("#scVid"), sl = this.T.cur();
    if (v.dataset.url !== sl.url) { v.dataset.url = sl.url; v.src = sl.url; this._stripFor = null; }
    else { v.currentTime = sl.in; this.tileDraw(); this.tileStrip(); }
  },
  tileClamp() {
    const v = $("#scVid"), sl = this.T.cur(), D = v.duration || 0;
    const w = sl.mode === "range" ? sl.dur : 0;
    sl.in = Math.max(0, Math.min(sl.in, Math.max(0, D - w - 0.02)));
  },
  tileDraw() {
    const v = $("#scVid"), sl = this.T.cur(), D = v.duration || 1, win = $("#scWin");
    win.classList.toggle("point", sl.mode !== "range");
    win.style.left = (100 * sl.in / D) + "%";
    win.style.width = sl.mode === "range" ? (100 * sl.dur / D) + "%" : "";
    $("#scWinT").textContent = sl.mode === "range" ? `${fmtT(sl.in)} · ${sl.dur.toFixed(2)}s` : fmtT(sl.in);
  },
  tileStrip() {
    const v = $("#scVid"), sl = this.T.cur();
    if (!v.duration || this._stripFor === sl.url) return;
    this._stripFor = sl.url;
    const n = 14, base = sl.url.replace("/m/", "/fr/");
    $("#scStrip").innerHTML = Array.from({length: n}, (_, k) => `<img src="${base}?t=${((k + 0.5) * v.duration / n).toFixed(2)}&w=160">`).join("");
  },
  tileNudge(d) {
    const v = $("#scVid"), sl = this.T.cur();
    v.pause(); this.T.playing = false;
    sl.in += d; this.tileClamp(); sl.changed = true; v.currentTime = sl.in; this.tileDraw();
    clearTimeout(this._nudgeT); this._nudgeT = setTimeout(() => this.tileSlots(), 300);
  },
  tilePlay() {
    const v = $("#scVid"), T = this.T, sl = T.cur();
    if (T.playing) { v.pause(); T.playing = false; return; }
    v.currentTime = sl.in; T.playing = sl.mode === "range"; v.play();
    if (sl.mode !== "range") setTimeout(() => v.pause(), 1500);
  },
  async saveTile() {
    const T = this.T; if (!T) return;
    const edits = T.d.slots.filter(sl => sl.changed && (sl.src !== sl.orig.src || Math.abs(sl.in - sl.orig.in) > 0.005))
      .map(sl => ({key: sl.key, idx: sl.idx, src: sl.src, in: +sl.in.toFixed(3)}));
    const i = T.d.i;
    this.closeTile();
    if (!edits.length) return;
    this.runTask("set_slots", [i, edits], res => {
      this.board = res.frames; this.scenes = res.scenes; this.S.locked = false; this.renderBoard();
      this.toast(`Đã đổi ô ${i + 1}.`);
    });
  },

  /* ---------------- 5 looks ---------------- */
  bindLook() {
    const upd = () => this.applyLook();
    ["#tGrain", "#tDust", "#tFrame"].forEach(s => $(s).onchange = upd);
    $("#tStr").onchange = upd;
    $("#lutMix").oninput = () => $("#lutMixV").textContent = Math.round($("#lutMix").value * 100) + "%";
    $("#lutMix").onchange = upd;
    $$("[data-adj]").forEach(el => {
      el.oninput = () => $(`[data-av="${el.dataset.adj}"]`).textContent = (+el.value > 0 ? "+" : "") + Math.round(el.value * 100);
      el.onchange = upd;
    });
    $("#adjReset").onclick = () => { $$("[data-adj]").forEach(el => { el.value = 0; el.oninput(); }); upd(); };
    $("#btnLut").onclick = async () => { const r = await call("pick_lut"); this.onDropped(r); };
  },
  async loadLuts() {
    const r = await call("list_luts");
    const cur = (this.S.look || {}).lut || "";
    const items = [{path: "", name: "Không dùng LUT", thumb: null}].concat(r.luts || []);
    $("#lutList").innerHTML = items.map(l => `<div class="lut ${l.path === cur ? "on" : ""}" data-lut="${esc(l.path)}">
      ${l.thumb ? `<img src="${l.thumb}">` : `<div class="lut-none">${l.path ? "" : "∅"}</div>`}
      <span>${esc(l.name)}</span>${l.path ? `<i data-rm="${esc(l.path)}" title="Xoá khỏi thư viện">✕</i>` : ""}</div>`).join("");
    $$("[data-lut]").forEach(el => el.onclick = e => {
      if (e.target.dataset.rm) return;
      this.S.look.lut = el.dataset.lut || null;
      $$("[data-lut]").forEach(x => x.classList.toggle("on", x === el));
      this.applyLook();
    });
    $$("[data-rm]").forEach(el => el.onclick = async e => {
      e.stopPropagation();
      await call("remove_lut", el.dataset.rm);
      if (this.S.look.lut === el.dataset.rm) { this.S.look.lut = null; this.applyLook(); }
      this.loadLuts();
    });
  },
  async loadLooks() {
    const S = this.S, L = S.look;
    const cat = S.looks;
    const def = cat.find(c => c.id === L.preset) || cat[0];
    $("#tGrain").checked = L.grain != null ? L.grain > 0 : def.film;
    $("#tDust").checked = L.dust != null ? L.dust > 0 : def.dust;
    $("#tFrame").checked = L.frame != null ? !!L.frame : def.frame;
    $("#tStr").value = L.strength || 1;
    $("#lutMix").value = L.lut_mix != null ? L.lut_mix : 1; $("#lutMix").oninput();
    $$("[data-adj]").forEach(el => { el.value = (L.adj || {})[el.dataset.adj] || 0; el.oninput(); });
    $("#lookGrid").innerHTML = cat.map(c => `<div class="lk ${c.id === L.preset ? "on" : ""}" data-lk="${c.id}"><img><div><b>${esc(c.name)}</b><span>${esc(c.desc)}</span></div></div>`).join("");
    $$(".lk").forEach(el => el.onclick = () => {
      const c = cat.find(x => x.id === el.dataset.lk);
      $("#tGrain").checked = c.film; $("#tDust").checked = c.dust; $("#tFrame").checked = c.frame;
      this.S.look = Object.assign({}, this.S.look, {preset: c.id, strength: +$("#tStr").value});
      $$(".lk").forEach(x => x.classList.toggle("on", x === el));
      this.applyLook();
    });
    const pv = await call("look_previews");
    if (pv.error) { $("#lookBig").innerHTML = `<p class="hint">Chưa có khung hình xem trước (app vừa mở lại). Quay lại bước 4 bấm “Dựng kịch bản & xem trước”.</p>`; return; }
    $$(".lk").forEach(el => $("img", el).src = pv[el.dataset.lk]);
    this.loadLuts();
    this.applyLook();
  },
  async applyLook() {
    const S = this.S;
    const look = {preset: S.look.preset, strength: +$("#tStr").value,
      grain: $("#tGrain").checked ? 0.03 : 0, dust: $("#tDust").checked ? 1.2 : 0,
      scratch: $("#tDust").checked ? 0.12 : 0, frame: $("#tFrame").checked,
      lut: S.look.lut || null, lut_mix: +$("#lutMix").value, adj: {}};
    $$("[data-adj]").forEach(el => look.adj[el.dataset.adj] = +el.value);
    S.look = look;
    const r = await call("set_look", look);
    const fr = r.frames || [];
    const pick = fr.length > 3 ? [fr[0], fr[Math.floor(fr.length / 2)], fr[fr.length - 2]] : fr;
    $("#lookBig").innerHTML = pick.map(u => `<img src="${u}">`).join("");
  },

  /* ---------------- 6 text ---------------- */
  bindText() {
    $("#btnTextPrev").onclick = async () => {
      // save the latest words and style before rendering
      clearTimeout(this._tx); clearTimeout(this._ts);
      const t = {}; $$("[data-tf]").forEach(x => t[x.dataset.tf] = x.value);
      this.S = await call("set_text", t);
      if (this._tsDirty) { this.S = await call("set_tstyle", this.tsCur()); this._tsDirty = false; this._tsLocal = null; }
      if (!Object.values(t).some(v => v.trim())) return this.toast("Chưa có chữ nào — gõ chữ ở trên trước nhé.", true);
      this.runTask("preview_text", [], res => {
        $("#textPrev").innerHTML = (res.videos || []).map(u => `<video src="${u}" autoplay loop muted playsinline controls></video>`).join("") || `<p class="hint">Phong cách này không có cảnh chữ.</p>`;
      });
    };
    $("#tsReset").onclick = async () => { clearTimeout(this._ts); this._tsLocal = null; this._tsDirty = false; this.S = await call("set_tstyle", null); this.renderTStyle(); };
    const TOG = {tsOutline: "outline", tsShadow: "shadow", tsGlow: "glow"};
    Object.keys(TOG).forEach(id => $("#" + id).onchange = () => this.tsSet({[TOG[id]]: $("#" + id).checked}));
    $("#tsSize").oninput = () => { $("#tsSizeV").textContent = Math.round($("#tsSize").value * 100) + "%"; this.tsSet({size: +$("#tsSize").value}, true); };
  },
  renderText() {
    const S = this.S, fields = S.styles[S.style].text;
    $("#textFields").innerHTML = fields.map(f => `<label>${esc(f.label)}<input data-tf="${f.id}" placeholder="${esc(f.ph)} — để trống nếu không cần" value="${esc(S.text[f.id] || "")}"></label>`).join("");
    $$("[data-tf]").forEach(i => i.oninput = () => {
      clearTimeout(this._tx);
      this._tx = setTimeout(async () => {
        const t = {}; $$("[data-tf]").forEach(x => t[x.dataset.tf] = x.value);
        this.S = await call("set_text", t);
      }, 350);
    });
    $("#textPrev").innerHTML = "";
    $$("[data-tf]").forEach(i => i.addEventListener("input", () => this.tsSamples()));
    this.renderTStyle();
  },
  tsCur() {
    const S = this.S, d = S.textfx.defaults[S.style] || S.textfx.defaults["phim-cu"];
    return Object.assign({}, d, S.tstyle || {}, this._tsLocal || {});
  },
  tsSet(patch, debounce) {
    this._tsLocal = Object.assign(this._tsLocal || {}, patch);
    this._tsDirty = true;
    this.renderTStyle(debounce);
    clearTimeout(this._ts);
    this._ts = setTimeout(async () => {
      const st = this.tsCur();
      this._tsLocal = null; this._tsDirty = false;
      this.S = await call("set_tstyle", st);
      this.renderTStyle();
    }, debounce ? 300 : 0);
  },
  tsSample() {
    const vals = $$("[data-tf]").map(x => x.value.trim()).filter(Boolean);
    return vals.length ? vals[vals.length - 1] : "Khe Sanh";
  },
  tsSamples() { const t = this.tsSample(); $$(".ts-font .smp").forEach(e => e.textContent = t); },
  renderTStyle(keepInputs) {
    const S = this.S, C = S.textfx, cur = this.tsCur();
    $("#tsMode").textContent = (S.tstyle || this._tsLocal) ? "· đang dùng kiểu chữ m chọn" : "· đang dùng kiểu mặc định của phong cách";
    const smp = esc(this.tsSample());
    const grad = c => c.length > 1 ? `linear-gradient(${c[0]}, ${c[1]})` : c[0];
    $("#tsFonts").innerHTML = C.fonts.map(f => `<div class="ts-font ${cur.font === f.id ? "on" : ""}" data-font="${f.id}">
      <div class="smp" style="font-family:'${f.css}'">${smp}</div><span>${esc(f.label)}</span></div>`).join("");
    const isCustom = typeof cur.color === "string" && cur.color.startsWith("#");
    if (!keepInputs) {
      $("#tsColors").innerHTML = C.colors.map(c => `<div class="ts-sw ${cur.color === c.id ? "on" : ""}" data-color="${c.id}" title="${esc(c.label)}" style="background:${grad(c.css)}"></div>`).join("")
        + `<label class="ts-custom ${isCustom ? "on" : ""}">Màu khác <input type="color" id="tsPick" value="${isCustom ? cur.color : "#ffe04d"}"></label>`;
      $("#tsSize").value = cur.size || 1; $("#tsSizeV").textContent = Math.round((cur.size || 1) * 100) + "%";
      $$("[data-color]").forEach(b => b.onclick = () => this.tsSet({color: b.dataset.color}));
      $("#tsPick").oninput = e => this.tsSet({color: e.target.value}, true);
    } else {
      $$("[data-color]").forEach(b => b.classList.toggle("on", cur.color === b.dataset.color));
      $(".ts-custom").classList.toggle("on", isCustom);
    }
    $("#tsEffects").innerHTML = C.effects.map(e => `<span class="ts-chip ${cur.effect === e.id ? "on" : ""}" data-eff="${e.id}">${esc(e.label)}</span>`).join("");
    $("#tsPos").innerHTML = C.positions.map(p => `<span class="ts-chip ${cur.pos === p.id ? "on" : ""}" data-pos="${p.id}">${esc(p.label)}</span>`).join("");
    $("#tsOutline").checked = !!cur.outline; $("#tsShadow").checked = !!cur.shadow; $("#tsGlow").checked = !!cur.glow;
    // show the chosen colour on the font samples
    const col = isCustom ? cur.color : grad((C.colors.find(c => c.id === cur.color) || C.colors[0]).css);
    $$(".ts-font .smp").forEach(e => { e.style.background = col; e.style.webkitBackgroundClip = "text"; e.style.color = "transparent"; });
    $$("[data-font]").forEach(b => b.onclick = () => this.tsSet({font: b.dataset.font}));
    $$("[data-eff]").forEach(b => b.onclick = () => this.tsSet({effect: b.dataset.eff}));
    $$("[data-pos]").forEach(b => b.onclick = () => this.tsSet({pos: b.dataset.pos}));
  },

  /* ---------------- 7 export ---------------- */
  bindExport() {
    $$("input[name=res]").forEach(r => r.onchange = () => this.resWarn());
    $("#btnRender").onclick = () => this.runTask("render", ["final", {no_music: $("#xNoMusic").checked, capcut: $("#xCapcut").checked,
                                                                     res: +($("input[name=res]:checked") || {value: 1080}).value}], async res => {
      this.toast("Xong! Video đã mở.");
      this.setState(await call("open_project", this.S.dir));
    });
  },
  resWarn() {
    const want = +($("input[name=res]:checked") || {value: 1080}).value;
    const src = this.S.src_long || 0, need = want * 16 / 9;
    $("#resWarn").textContent = src && src < need - 8
      ? `⚠ Video gốc chỉ ${src}px cạnh dài — xuất ${want === 2160 ? "4K" : "2K"} sẽ không nét hơn thật, chỉ to file hơn.` : "";
  },
  renderOutputs() {
    const o = (this.S && this.S.outputs) || [];
    $("#outputs").innerHTML = o.map(p => `<div class="out"><span>${esc(p.split("/").pop())}</span><span><button class="ghost small" data-play="${esc(p)}">▶ Xem</button> <button class="ghost small" data-reveal="${esc(p)}">Mở thư mục</button></span></div>`).join("") || `<p class="hint">Chưa xuất video nào.</p>`;
    $$("[data-play]").forEach(b => b.onclick = () => call("play", b.dataset.play));
    $$("[data-reveal]").forEach(b => b.onclick = () => call("open_path", b.dataset.reveal));
  },

  /* ---------------- background tasks ---------------- */
  async runTask(name, args, onDone) {
    const r = await call(name, ...args);
    if (r && r.error) return this.toast(r.error, true);
    $("#busy").classList.remove("hidden");
    const tick = async () => {
      const s = await call("status");
      $("#busyMsg").textContent = s.msg || "…";
      $("#busyBar").style.width = Math.round(100 * (s.pct || 0)) + "%";
      $("#busyEta").textContent = s.eta ? "còn ~" + Math.ceil(s.eta / 60) + " phút" : Math.round(100 * (s.pct || 0)) + "%";
      if (!s.done) return setTimeout(tick, 600);
      $("#busy").classList.add("hidden");
      if (s.error) return this.toast(s.error, true);
      onDone && onDone(s.result || {});
    };
    tick();
  },
};

function confirmBox(msg) { try { return window.confirm(msg); } catch (e) { return true; } }
window.app = app;
window.addEventListener("unhandledrejection", e => app.toast("Lỗi: " + ((e.reason && (e.reason.message || e.reason)) || "không rõ"), true));
window.addEventListener("error", e => app.toast("Lỗi giao diện: " + e.message, true));
window.addEventListener("pywebviewready", () => app.boot());
