(() => {
  "use strict";

  const state = {
    accessToken: localStorage.getItem("vc_access") || "",
    refreshToken: localStorage.getItem("vc_refresh") || "",
    user: null,
    activeTab: "gallery",
    galleryFilter: "photo,video",
    currentFolderId: null,
    showTrash: false,
    searchQuery: "",
    activeModalFile: null,
  };

  // --- Utilities ---
  function $(id) { return document.getElementById(id); }

  function toast(msg, type = "success") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function fmtBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0, val = bytes;
    while (val >= 1024 && i < units.length - 1) { val /= 1024; i++; }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function escapeHtml(str) {
    return String(str ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function mediaUrl(path) {
    const sep = path.includes("?") ? "&" : "?";
    return `${path}${sep}token=${encodeURIComponent(state.accessToken)}`;
  }

  function saveTokens(access, refresh) {
    state.accessToken = access || "";
    if (refresh !== undefined) state.refreshToken = refresh || "";
    if (state.accessToken) localStorage.setItem("vc_access", state.accessToken);
    else localStorage.removeItem("vc_access");
    if (state.refreshToken) localStorage.setItem("vc_refresh", state.refreshToken);
    else localStorage.removeItem("vc_refresh");
  }

  async function api(url, opts = {}, retry = true) {
    const headers = Object.assign({}, opts.headers || {});
    if (state.accessToken) headers["Authorization"] = `Bearer ${state.accessToken}`;
    if (opts.body && !(opts.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, { ...opts, headers });
    if (res.status === 401 && retry && state.refreshToken) {
      const ref = await fetch("/api/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: state.refreshToken }),
      });
      if (ref.ok) {
        const data = await ref.json();
        saveTokens(data.access_token);
        return api(url, opts, false);
      } else {
        logoutLocal();
        throw new Error("Sessione scaduta. Effettua nuovamente l'accesso.");
      }
    }
    if (!res.ok) {
      let detail = `Errore ${res.status}`;
      try {
        const err = await res.json();
        detail = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
      } catch {}
      throw new Error(detail);
    }
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) return res.json();
    return res.text();
  }

  function logoutLocal() {
    saveTokens("", "");
    state.user = null;
    $("app-shell").classList.add("hidden");
    $("view-auth").classList.remove("hidden");
  }

  // --- Bootstrap ---
  async function boot() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    try {
      const status = await fetch("/api/setup/status").then((r) => r.json());
      document.title = status.cloud_name || "VaultCloud";
      $("auth-cloud-title").textContent = status.cloud_name || "VaultCloud";
      $("sidebar-cloud-name").textContent = status.cloud_name || "VaultCloud";

      if (status.needs_setup) {
        showSetupWizard(status);
        return;
      }

      if (status.allow_registration) {
        $("auth-switch-wrap").classList.remove("hidden");
      }

      if (state.accessToken) {
        try {
          state.user = await api("/api/auth/me");
          enterApp();
          return;
        } catch {
          saveTokens("", "");
        }
      }
      $("view-auth").classList.remove("hidden");
    } catch (err) {
      toast("Impossibile contattare il server: " + err.message, "error");
    }
  }

  // --- Setup Wizard ---
  function showSetupWizard(status) {
    $("view-setup").classList.remove("hidden");
    const list = $("setup-disk-list");
    list.innerHTML = "";
    const disks = status.disks || [];
    let picked = false;

    disks.forEach((d) => {
      const card = document.createElement("div");
      const canUse = d.mounted && d.writable && d.suggested_path;
      card.className = `disk-card ${canUse ? "" : "disabled"}`;
      card.innerHTML = `
        <div class="disk-header">
          <strong>${escapeHtml(d.label)}</strong>
          <span class="pill ${canUse ? "green" : "red"}">${d.mounted ? (d.writable ? "Pronto" : "Sola lettura") : "Non montato"}</span>
        </div>
        <div class="muted xs">${escapeHtml(d.device)} • ${escapeHtml(d.fstype.toUpperCase())} • ${escapeHtml(d.mountpoint || "—")}</div>
        <div class="progress-bar mt-12"><div class="progress-fill" style="width:${d.used_percent}%"></div></div>
        <div class="muted xs mt-12">Liberi: <strong>${fmtBytes(d.free_bytes)}</strong> / ${fmtBytes(d.total_bytes)}</div>
      `;
      if (canUse) {
        card.addEventListener("click", () => {
          list.querySelectorAll(".disk-card").forEach((c) => c.classList.remove("selected"));
          card.classList.add("selected");
          $("setup-storage-path").value = d.suggested_path;
        });
        if (!picked) {
          picked = true;
          card.classList.add("selected");
          $("setup-storage-path").value = d.suggested_path;
        }
      }
      list.appendChild(card);
    });
  }

  $("setup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("setup-submit-btn");
    btn.disabled = true;
    try {
      const data = await fetch("/api/setup/initialize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cloud_name: $("setup-cloud-name").value.trim(),
          admin_name: $("setup-admin-name").value.trim(),
          admin_email: $("setup-email").value.trim(),
          admin_password: $("setup-password").value,
          storage_path: $("setup-storage-path").value.trim(),
          vpn_public_endpoint: $("setup-vpn-endpoint").value.trim(),
          vpn_listen_port: parseInt($("setup-vpn-port").value, 10) || 51820,
        }),
      }).then(async (r) => {
        const j = await r.json();
        if (!r.ok) throw new Error(j.detail || "Errore configurazione");
        return j;
      });
      saveTokens(data.access_token, data.refresh_token);
      state.user = await api("/api/auth/me");
      $("view-setup").classList.add("hidden");
      toast("Cloud configurato con successo!");
      enterApp();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  // --- Auth ---
  let isRegisterMode = false;
  $("auth-switch-btn").addEventListener("click", () => {
    isRegisterMode = !isRegisterMode;
    $("login-form").classList.toggle("hidden", isRegisterMode);
    $("register-form").classList.toggle("hidden", !isRegisterMode);
    $("auth-subtitle").textContent = isRegisterMode ? "Crea un nuovo account" : "Accedi al tuo cloud privato";
    $("auth-switch-btn").textContent = isRegisterMode ? "Hai già un account? Accedi" : "Non hai un account? Registrati";
  });

  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: $("login-email").value.trim(),
          password: $("login-password").value,
          device_name: navigator.userAgent.slice(0, 60),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Credenziali non valide");
      saveTokens(data.access_token, data.refresh_token);
      state.user = await api("/api/auth/me");
      $("view-auth").classList.add("hidden");
      enterApp();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("register-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await fetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          display_name: $("reg-name").value.trim(),
          email: $("reg-email").value.trim(),
          password: $("reg-password").value,
          device_name: navigator.userAgent.slice(0, 60),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Registrazione fallita");
      saveTokens(data.access_token, data.refresh_token);
      state.user = await api("/api/auth/me");
      $("view-auth").classList.add("hidden");
      enterApp();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  async function performLogout() {
    try {
      await api("/api/auth/logout", {
        method: "POST",
        body: JSON.stringify({ refresh_token: state.refreshToken }),
      });
    } catch {}
    logoutLocal();
  }
  $("logout-btn").addEventListener("click", performLogout);
  $("mobile-logout-btn").addEventListener("click", performLogout);

  // --- Main App ---
  function enterApp() {
    $("app-shell").classList.remove("hidden");
    $("sidebar-cloud-name").textContent = state.user.cloud_name || "VaultCloud";
    $("sidebar-user-name").textContent = state.user.display_name || state.user.email;
    $("sidebar-user-email").textContent = state.user.email;

    const isAdmin = state.user.role === "admin";
    document.querySelectorAll(".admin-only").forEach((el) => {
      el.classList.toggle("hidden", !isAdmin);
    });

    refreshStats();
    switchTab("gallery");
  }

  async function refreshStats() {
    try {
      const s = await api("/api/files/stats");
      const pct = s.disk_total_bytes ? Math.round((s.disk_used_bytes / s.disk_total_bytes) * 100) : 0;
      $("sidebar-disk-pct").textContent = `${pct}%`;
      $("sidebar-disk-fill").style.width = `${pct}%`;
      $("sidebar-disk-info").textContent = `${fmtBytes(s.disk_free_bytes)} liberi • Tuoi file: ${fmtBytes(s.user_used_bytes)}`;
    } catch {}
  }

  const TAB_TITLES = {
    gallery: "Galleria Foto & Video",
    files: "File & Cartelle",
    vpn: "VPN WireGuard",
    disks: "Gestione Dischi",
    settings: "Impostazioni",
  };

  function switchTab(tab) {
    state.activeTab = tab;
    $("page-title").textContent = TAB_TITLES[tab] || "VaultCloud";
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    $(`tab-${tab}`).classList.remove("hidden");
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tab);
    });

    if (tab === "gallery") loadGallery();
    else if (tab === "files") loadFiles();
    else if (tab === "vpn") loadVpn();
    else if (tab === "disks") loadDisks();
    else if (tab === "settings") loadSettings();
  }

  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  let searchTimer;
  $("global-search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.searchQuery = e.target.value.trim();
      if (state.activeTab === "gallery") loadGallery();
      else if (state.activeTab === "files") loadFiles();
    }, 250);
  });

  // --- Upload (Single + Chunked for large videos) ---
  const CHUNK_THRESHOLD = 10 * 1024 * 1024; // 10 MB
  const CHUNK_SIZE = 8 * 1024 * 1024; // 8 MB

  async function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;

    const banner = $("upload-banner");
    const statusText = $("upload-status-text");
    const statusPct = $("upload-status-pct");
    const fill = $("upload-progress-fill");
    banner.classList.remove("hidden");

    const folderId = state.activeTab === "files" && !state.showTrash ? state.currentFolderId : null;
    let uploaded = 0;

    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      statusText.textContent = `Caricamento (${i + 1}/${files.length}): ${file.name}`;
      try {
        if (file.size > CHUNK_THRESHOLD) {
          await uploadChunked(file, folderId, (pct) => {
            statusPct.textContent = `${pct}%`;
            fill.style.width = `${pct}%`;
          });
        } else {
          await uploadSingle(file, folderId, (pct) => {
            statusPct.textContent = `${pct}%`;
            fill.style.width = `${pct}%`;
          });
        }
        uploaded++;
      } catch (err) {
        toast(`Errore upload ${file.name}: ${err.message}`, "error");
      }
    }

    banner.classList.add("hidden");
    fill.style.width = "0%";
    if (uploaded > 0) {
      toast(`${uploaded} file caricati con successo!`);
      refreshStats();
      if (state.activeTab === "gallery") loadGallery();
      if (state.activeTab === "files") loadFiles();
    }
  }

  function uploadSingle(file, folderId, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/files/upload");
      xhr.setRequestHeader("Authorization", `Bearer ${state.accessToken}`);
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable) onProgress(Math.round((ev.loaded / ev.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else {
          let detail = "Upload fallito";
          try { detail = JSON.parse(xhr.responseText).detail || detail; } catch {}
          reject(new Error(detail));
        }
      };
      xhr.onerror = () => reject(new Error("Errore di rete durante l'upload"));
      const form = new FormData();
      form.append("file", file);
      if (folderId) form.append("folder_id", folderId);
      xhr.send(form);
    });
  }

  async function uploadChunked(file, folderId, onProgress) {
    const totalChunks = Math.ceil(file.size / CHUNK_SIZE);
    const init = await api("/api/files/upload/init", {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        mime_type: file.type || "application/octet-stream",
        total_size: file.size,
        total_chunks: totalChunks,
        folder_id: folderId,
      }),
    });
    for (let idx = 0; idx < totalChunks; idx++) {
      const start = idx * CHUNK_SIZE;
      const end = Math.min(start + CHUNK_SIZE, file.size);
      const blob = file.slice(start, end);
      const form = new FormData();
      form.append("chunk", blob, `part-${idx}`);
      await api(`/api/files/upload/${init.upload_id}/chunk?chunk_index=${idx}`, {
        method: "PUT",
        body: form,
      });
      onProgress(Math.round(((idx + 1) / totalChunks) * 98));
    }
    const done = await api(`/api/files/upload/${init.upload_id}/complete`, { method: "POST" });
    onProgress(100);
    return done;
  }

  $("file-upload-input").addEventListener("change", (e) => {
    uploadFiles(e.target.files);
    e.target.value = "";
  });

  const dz = $("dropzone");
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("dragover"); }));
  dz.addEventListener("drop", (e) => uploadFiles(e.dataTransfer.files));

  // --- Gallery ---
  document.querySelectorAll("[data-gallery-filter]").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.galleryFilter = chip.dataset.galleryFilter;
      document.querySelectorAll("[data-gallery-filter]").forEach((c) => c.classList.toggle("active", c === chip));
      loadGallery();
    });
  });

  async function loadGallery() {
    const params = new URLSearchParams();
    if (state.galleryFilter === "favorites") params.set("favorites", "true");
    else params.set("category", state.galleryFilter);
    if (state.searchQuery) params.set("search", state.searchQuery);

    try {
      const data = await api(`/api/files?${params.toString()}`);
      const grid = $("gallery-grid");
      grid.innerHTML = "";
      $("gallery-empty").classList.toggle("hidden", data.files.length > 0);

      data.files.forEach((f) => {
        const tile = document.createElement("div");
        tile.className = "media-tile";
        if (f.category === "photo") {
          const src = f.thumbnail_url ? mediaUrl(f.thumbnail_url) : mediaUrl(f.stream_url);
          tile.innerHTML = `
            <img src="${src}" alt="${escapeHtml(f.original_name)}" loading="lazy" />
            ${f.is_favorite ? '<span class="badge-fav">★</span>' : ""}
            <div class="tile-caption">${escapeHtml(f.original_name)}</div>
          `;
        } else {
          tile.innerHTML = `
            <div class="video-placeholder">
              <div style="font-size:2rem">${f.category === "video" ? "🎬" : "📄"}</div>
              <div class="xs muted">${fmtBytes(f.size_bytes)}</div>
            </div>
            ${f.category === "video" ? '<span class="badge-video">▶ VIDEO</span>' : ""}
            ${f.is_favorite ? '<span class="badge-fav">★</span>' : ""}
            <div class="tile-caption">${escapeHtml(f.original_name)}</div>
          `;
        }
        tile.addEventListener("click", () => openMediaModal(f));
        grid.appendChild(tile);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // --- Files & Folders ---
  $("btn-new-folder").addEventListener("click", async () => {
    const name = prompt("Nome della nuova cartella:");
    if (!name || !name.trim()) return;
    try {
      await api("/api/files/folders", {
        method: "POST",
        body: JSON.stringify({ name: name.trim(), parent_id: state.currentFolderId }),
      });
      loadFiles();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-toggle-trash").addEventListener("click", () => {
    state.showTrash = !state.showTrash;
    $("btn-toggle-trash").textContent = state.showTrash ? "← Torna ai File" : "🗑️ Cestino";
    $("btn-empty-trash").classList.toggle("hidden", !state.showTrash);
    loadFiles();
  });

  $("btn-empty-trash").addEventListener("click", async () => {
    if (!confirm("Eliminare definitivamente tutti i file nel cestino?")) return;
    try {
      await api("/api/files/trash/empty", { method: "POST" });
      toast("Cestino svuotato");
      refreshStats();
      loadFiles();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  async function loadFiles() {
    const params = new URLSearchParams();
    if (state.showTrash) params.set("trashed", "true");
    else if (state.currentFolderId) params.set("folder_id", state.currentFolderId);
    if (state.searchQuery) params.set("search", state.searchQuery);

    try {
      const data = await api(`/api/files?${params.toString()}`);

      // Breadcrumbs
      const bc = $("breadcrumbs");
      bc.innerHTML = "";
      const rootBtn = document.createElement("button");
      rootBtn.className = "crumb";
      rootBtn.textContent = state.showTrash ? "🗑️ Cestino" : "🏠 Root";
      rootBtn.addEventListener("click", () => {
        state.showTrash = false;
        state.currentFolderId = null;
        $("btn-toggle-trash").textContent = "🗑️ Cestino";
        $("btn-empty-trash").classList.add("hidden");
        loadFiles();
      });
      bc.appendChild(rootBtn);
      (data.breadcrumbs || []).forEach((b) => {
        const sep = document.createElement("span");
        sep.textContent = "/";
        sep.className = "muted";
        bc.appendChild(sep);
        const btn = document.createElement("button");
        btn.className = "crumb";
        btn.textContent = b.name;
        btn.addEventListener("click", () => { state.currentFolderId = b.id; loadFiles(); });
        bc.appendChild(btn);
      });

      // Folders
      const fGrid = $("folder-list");
      fGrid.innerHTML = "";
      (data.folders || []).forEach((folder) => {
        const card = document.createElement("div");
        card.className = "folder-card";
        card.innerHTML = `
          <div class="folder-title"><span>📁</span><span>${escapeHtml(folder.name)}</span></div>
          <button class="icon-btn" title="Elimina cartella">🗑️</button>
        `;
        card.querySelector(".folder-title").addEventListener("click", () => {
          state.currentFolderId = folder.id;
          loadFiles();
        });
        card.querySelector(".icon-btn").addEventListener("click", async (ev) => {
          ev.stopPropagation();
          if (!confirm(`Eliminare la cartella "${folder.name}"? I file interni andranno nel cestino.`)) return;
          await api(`/api/files/folders/${folder.id}`, { method: "DELETE" });
          loadFiles();
        });
        fGrid.appendChild(card);
      });

      // Files
      const list = $("file-list");
      list.innerHTML = "";
      const isEmpty = !data.folders.length && !data.files.length;
      $("files-empty").classList.toggle("hidden", !isEmpty);

      const icons = { photo: "🖼️", video: "🎬", audio: "🎵", document: "📄", other: "📦" };
      data.files.forEach((f) => {
        const row = document.createElement("div");
        row.className = "file-row";
        const thumbHtml = f.thumbnail_url
          ? `<img class="file-thumb-sm" src="${mediaUrl(f.thumbnail_url)}" alt="" />`
          : `<div class="file-thumb-sm">${icons[f.category] || "📄"}</div>`;

        row.innerHTML = `
          <div class="file-row-main">
            ${thumbHtml}
            <div class="file-info">
              <strong>${escapeHtml(f.original_name)}</strong>
              <span class="muted xs">${fmtBytes(f.size_bytes)} • ${f.category} • ${new Date(f.created_at).toLocaleDateString()}</span>
            </div>
          </div>
          <div class="btn-row">
            ${state.showTrash
              ? `<button class="btn btn-secondary btn-sm btn-restore">Ripristina</button>
                 <button class="btn btn-danger btn-sm btn-del">Elimina</button>`
              : `<button class="icon-btn btn-fav" title="Preferito">${f.is_favorite ? "★" : "☆"}</button>
                 <a class="icon-btn" style="display:inline-flex;align-items:center;justify-content:center;text-decoration:none" href="${mediaUrl(f.download_url)}" download title="Scarica">⬇</a>
                 <button class="icon-btn btn-del" title="Cestina">🗑️</button>`}
          </div>
        `;
        row.querySelector(".file-row-main").addEventListener("click", () => openMediaModal(f));

        if (state.showTrash) {
          row.querySelector(".btn-restore").addEventListener("click", async () => {
            await api(`/api/files/${f.id}/restore`, { method: "POST" });
            toast("File ripristinato");
            loadFiles();
          });
          row.querySelector(".btn-del").addEventListener("click", async () => {
            if (!confirm("Eliminare definitivamente questo file?")) return;
            await api(`/api/files/${f.id}?permanent=true`, { method: "DELETE" });
            refreshStats();
            loadFiles();
          });
        } else {
          row.querySelector(".btn-fav").addEventListener("click", async () => {
            await api(`/api/files/${f.id}`, { method: "PATCH", body: JSON.stringify({ is_favorite: !f.is_favorite }) });
            loadFiles();
          });
          row.querySelector(".btn-del").addEventListener("click", async () => {
            await api(`/api/files/${f.id}`, { method: "DELETE" });
            toast("Spostato nel cestino");
            loadFiles();
          });
        }
        list.appendChild(row);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // --- Media Lightbox ---
  function openMediaModal(f) {
    state.activeModalFile = f;
    $("media-modal-title").textContent = f.original_name;
    $("media-download-link").href = mediaUrl(f.download_url);
    $("media-fav-btn").textContent = f.is_favorite ? "★ Preferito" : "☆ Preferito";
    $("media-modal-meta").textContent = `${fmtBytes(f.size_bytes)} • ${f.mime_type} • Disco: ${f.storage_root}`;

    const body = $("media-modal-body");
    body.innerHTML = "";
    if (f.category === "photo") {
      body.innerHTML = `<img src="${mediaUrl(f.stream_url)}" alt="${escapeHtml(f.original_name)}" />`;
    } else if (f.category === "video") {
      body.innerHTML = `<video controls playsinline autoplay src="${mediaUrl(f.stream_url)}"></video>`;
    } else if (f.category === "audio") {
      body.innerHTML = `<audio controls autoplay src="${mediaUrl(f.stream_url)}" style="width:90%"></audio>`;
    } else {
      body.innerHTML = `<div style="padding:36px;text-align:center"><div style="font-size:3rem">📄</div><p class="muted">Usa "Scarica" per aprire questo file sul dispositivo.</p></div>`;
    }
    $("media-modal").classList.remove("hidden");
  }

  function closeMediaModal() {
    $("media-modal").classList.add("hidden");
    $("media-modal-body").innerHTML = "";
    state.activeModalFile = null;
  }

  $("media-close-btn").addEventListener("click", closeMediaModal);
  $("media-modal-backdrop").addEventListener("click", closeMediaModal);
  $("media-fav-btn").addEventListener("click", async () => {
    const f = state.activeModalFile;
    if (!f) return;
    const updated = await api(`/api/files/${f.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_favorite: !f.is_favorite }),
    });
    state.activeModalFile = updated;
    $("media-fav-btn").textContent = updated.is_favorite ? "★ Preferito" : "☆ Preferito";
    if (state.activeTab === "gallery") loadGallery();
    if (state.activeTab === "files") loadFiles();
  });
  $("media-delete-btn").addEventListener("click", async () => {
    const f = state.activeModalFile;
    if (!f) return;
    await api(`/api/files/${f.id}`, { method: "DELETE" });
    closeMediaModal();
    toast("File spostato nel cestino");
    if (state.activeTab === "gallery") loadGallery();
    if (state.activeTab === "files") loadFiles();
  });

  // --- VPN WireGuard ---
  async function loadVpn() {
    try {
      const [st, peers] = await Promise.all([api("/api/vpn/status"), api("/api/vpn/peers")]);
      $("vpn-status-box").innerHTML = `
        <div class="kv-row"><span>Interfaccia WireGuard</span><span class="pill ${st.interface_up ? "green" : "red"}">${escapeHtml(st.interface_name)}: ${st.interface_up ? "ATTIVA" : "NON AVVIATA"}</span></div>
        <div class="kv-row"><span>Strumenti wg installati</span><strong>${st.wg_tools_installed ? "Sì" : "No (esegui vpn/setup-wireguard.sh)"}</strong></div>
        <div class="kv-row"><span>URL Cloud via VPN</span><code>${escapeHtml(st.cloud_vpn_url)}</code></div>
        <div class="kv-row"><span>URL Cloud in LAN</span><code>${escapeHtml(st.cloud_lan_url)}</code></div>
        <div class="kv-row"><span>Chiave Pubblica Server</span><code>${escapeHtml(st.server_public_key || "—")}</code></div>
        <div class="kv-row"><span>File Server Generato</span><code>${escapeHtml(st.local_server_conf_path)}</code></div>
      `;

      if (state.user.role === "admin") {
        $("vpn-endpoint").value = st.public_endpoint || "";
        $("vpn-port").value = st.listen_port || 51820;
        $("vpn-subnet").value = st.subnet || "10.88.0.0/24";
        const fullCfg = await api("/api/settings");
        $("vpn-tunnel-mode").value = fullCfg.vpn.tunnel_mode || "split";
        $("vpn-dns").value = fullCfg.vpn.dns || "1.1.1.1, 9.9.9.9";
      }

      const list = $("vpn-peers-list");
      list.innerHTML = "";
      if (!peers.length) {
        list.innerHTML = `<p class="muted sm">Nessun dispositivo VPN configurato. Crea un profilo qui sopra per generare il QR code per il tuo telefono.</p>`;
      }
      peers.forEach((p) => {
        const row = document.createElement("div");
        row.className = "peer-row";
        row.innerHTML = `
          <div>
            <strong>${escapeHtml(p.name)}</strong>
            <span class="pill ${p.is_active ? "green" : "red"}">${p.is_active ? "Attivo" : "Disabilitato"}</span>
            <div class="muted xs">IP VPN: <code>${escapeHtml(p.client_ip)}</code> • Modalità: ${p.tunnel_mode === "full" ? "Full Tunnel" : "Split Tunnel"}</div>
          </div>
          <div class="btn-row">
            <button class="btn btn-primary btn-sm btn-qr">📱 QR Code</button>
            <a class="btn btn-secondary btn-sm" href="${mediaUrl(p.config_url)}" download>⬇ .conf</a>
            <button class="btn btn-secondary btn-sm btn-toggle">${p.is_active ? "Disattiva" : "Attiva"}</button>
            <button class="btn btn-danger btn-sm btn-del">Revoca</button>
          </div>
        `;
        row.querySelector(".btn-qr").addEventListener("click", () => openQrModal(p));
        row.querySelector(".btn-toggle").addEventListener("click", async () => {
          await api(`/api/vpn/peers/${p.id}/toggle`, { method: "PATCH" });
          toast("Stato peer aggiornato (esegui sync-wg-config.sh sul server)");
          loadVpn();
        });
        row.querySelector(".btn-del").addEventListener("click", async () => {
          if (!confirm(`Revocare l'accesso VPN per "${p.name}"?`)) return;
          await api(`/api/vpn/peers/${p.id}`, { method: "DELETE" });
          toast("Profilo VPN revocato");
          loadVpn();
        });
        list.appendChild(row);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function openQrModal(peer) {
    $("qr-modal-title").textContent = `VPN: ${peer.name} (${peer.client_ip})`;
    $("qr-modal-img").src = mediaUrl(peer.qr_url);
    $("qr-download-conf").href = mediaUrl(peer.config_url);
    $("qr-modal").classList.remove("hidden");
  }
  $("qr-close-btn").addEventListener("click", () => $("qr-modal").classList.add("hidden"));
  $("qr-modal-backdrop").addEventListener("click", () => $("qr-modal").classList.add("hidden"));

  $("btn-refresh-vpn").addEventListener("click", loadVpn);
  $("btn-download-server-wg").addEventListener("click", async () => {
    try {
      const confText = await api("/api/vpn/server-config");
      const blob = new Blob([confText], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "wg0.conf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("vpn-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/vpn/config", {
        method: "PUT",
        body: JSON.stringify({
          public_endpoint: $("vpn-endpoint").value.trim(),
          listen_port: parseInt($("vpn-port").value, 10),
          subnet: $("vpn-subnet").value.trim(),
          dns: $("vpn-dns").value.trim(),
          tunnel_mode: $("vpn-tunnel-mode").value,
        }),
      });
      toast("Configurazione WireGuard salvata!");
      loadVpn();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("vpn-add-peer-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("vpn-peer-name").value.trim();
    if (!name) return;
    try {
      const peer = await api("/api/vpn/peers", {
        method: "POST",
        body: JSON.stringify({ name, tunnel_mode: $("vpn-peer-mode").value }),
      });
      $("vpn-peer-name").value = "";
      toast(`Profilo VPN creato per ${peer.name}!`);
      await loadVpn();
      openQrModal(peer);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // --- Disks ---
  async function loadDisks() {
    try {
      const data = await api("/api/disks");
      $("active-disk-path").textContent = data.active_path;
      if ($("custom-disk-path")) $("custom-disk-path").value = data.active_path;

      const grid = $("disks-grid");
      grid.innerHTML = "";
      data.disks.forEach((d) => {
        const canUse = d.mounted && d.writable && d.suggested_path;
        const card = document.createElement("div");
        card.className = `disk-card ${d.is_active ? "active-disk" : ""} ${canUse ? "" : "disabled"}`;
        card.innerHTML = `
          <div class="disk-header">
            <strong>${escapeHtml(d.label)}</strong>
            <span class="pill ${d.is_active ? "green" : (canUse ? "" : "red")}">
              ${d.is_active ? "DISCO ATTIVO" : (d.mounted ? (d.writable ? "Disponibile" : "Sola lettura") : "Non montato")}
            </span>
          </div>
          <div class="muted xs">${escapeHtml(d.device)} • ${escapeHtml(d.model)}</div>
          <div class="muted xs">Mount: <code>${escapeHtml(d.mountpoint || "—")}</code> (${escapeHtml(d.fstype)})</div>
          <div class="progress-bar mt-12"><div class="progress-fill" style="width:${d.used_percent}%"></div></div>
          <div class="muted xs mt-12">Liberi: <strong>${fmtBytes(d.free_bytes)}</strong> su ${fmtBytes(d.total_bytes)} (${d.used_percent}% usato)</div>
        `;
        if (canUse && state.user.role === "admin") {
          card.addEventListener("click", () => {
            $("custom-disk-path").value = d.suggested_path;
            toast(`Percorso "${d.suggested_path}" selezionato. Premi "Attiva questo Disco" per confermare.`);
          });
        }
        grid.appendChild(card);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  $("btn-refresh-disks").addEventListener("click", loadDisks);
  $("btn-test-disk").addEventListener("click", async () => {
    try {
      const res = await api("/api/disks/test", {
        method: "POST",
        body: JSON.stringify({ path: $("custom-disk-path").value.trim() }),
      });
      toast(res.message, res.writable ? "success" : "error");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("custom-disk-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/disks/select", {
        method: "POST",
        body: JSON.stringify({
          path: $("custom-disk-path").value.trim(),
          migrate_existing: $("migrate-existing-files").checked,
        }),
      });
      let msg = `Disco attivo impostato su: ${res.active_path}`;
      if (res.migration) {
        msg += ` (Migrati: ${res.migration.migrated}, Errori: ${res.migration.errors})`;
      }
      toast(msg);
      refreshStats();
      loadDisks();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // --- Settings & Users ---
  async function loadSettings() {
    if (state.user.role !== "admin") return;
    try {
      const [cfg, users] = await Promise.all([api("/api/settings"), api("/api/auth/users")]);
      $("cfg-cloud-name").value = cfg.server.cloud_name;
      $("cfg-max-upload").value = cfg.storage.max_upload_mb;
      $("cfg-default-quota").value = cfg.storage.default_user_quota_gb;
      $("cfg-allowed-ext").value = (cfg.storage.allowed_extensions || []).join(", ");
      $("cfg-blocked-ext").value = (cfg.storage.blocked_extensions || []).join(", ");
      $("cfg-auto-organize").checked = !!cfg.storage.auto_organize_media;
      $("cfg-allow-reg").checked = !!cfg.auth.allow_registration;
      $("cfg-min-pw").value = cfg.auth.min_password_length;
      $("cfg-max-attempts").value = cfg.auth.max_login_attempts;
      $("cfg-thumb-size").value = cfg.media.thumbnail_size;
      $("cfg-thumb-quality").value = cfg.media.thumbnail_quality;
      $("cfg-gen-thumbs").checked = !!cfg.media.generate_thumbnails;

      const uList = $("users-list");
      uList.innerHTML = "";
      users.forEach((u) => {
        const row = document.createElement("div");
        row.className = "peer-row";
        row.innerHTML = `
          <div>
            <strong>${escapeHtml(u.display_name || u.email)}</strong>
            <span class="pill">${escapeHtml(u.role)}</span>
            <div class="muted xs">${escapeHtml(u.email)} • Usato: ${fmtBytes(u.used_bytes)}</div>
          </div>
          ${u.id !== state.user.id ? '<button class="btn btn-danger btn-sm btn-del">Elimina</button>' : '<span class="muted xs">Tu</span>'}
        `;
        const del = row.querySelector(".btn-del");
        if (del) {
          del.addEventListener("click", async () => {
            if (!confirm(`Eliminare l'utente ${u.email}?`)) return;
            await api(`/api/auth/users/${u.id}`, { method: "DELETE" });
            toast("Utente eliminato");
            loadSettings();
          });
        }
        uList.appendChild(row);
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  $("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const parseList = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          server: { cloud_name: $("cfg-cloud-name").value.trim() },
          storage: {
            max_upload_mb: parseInt($("cfg-max-upload").value, 10),
            default_user_quota_gb: parseFloat($("cfg-default-quota").value) || 0,
            allowed_extensions: parseList($("cfg-allowed-ext").value),
            blocked_extensions: parseList($("cfg-blocked-ext").value),
            auto_organize_media: $("cfg-auto-organize").checked,
          },
          auth: {
            allow_registration: $("cfg-allow-reg").checked,
            min_password_length: parseInt($("cfg-min-pw").value, 10),
            max_login_attempts: parseInt($("cfg-max-attempts").value, 10),
          },
          media: {
            generate_thumbnails: $("cfg-gen-thumbs").checked,
            thumbnail_size: parseInt($("cfg-thumb-size").value, 10),
            thumbnail_quality: parseInt($("cfg-thumb-quality").value, 10),
          },
        }),
      });
      $("sidebar-cloud-name").textContent = $("cfg-cloud-name").value.trim();
      toast("Impostazioni salvate!");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("change-pw-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: $("pw-current").value,
          new_password: $("pw-new").value,
        }),
      });
      $("pw-current").value = "";
      $("pw-new").value = "";
      toast("Password aggiornata! Accedi nuovamente con la nuova password.");
      logoutLocal();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("create-user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({
          email: $("new-user-email").value.trim(),
          password: $("new-user-pw").value,
          display_name: $("new-user-name").value.trim(),
          role: $("new-user-role").value,
        }),
      });
      $("new-user-email").value = "";
      $("new-user-pw").value = "";
      $("new-user-name").value = "";
      toast("Nuovo utente creato!");
      loadSettings();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  boot();
})();
