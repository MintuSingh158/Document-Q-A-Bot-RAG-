(() => {
  const state = {
    docs: [],
    hasSample: false,
    uploadingCount: 0,
    isSending: false,
    messages: [], // { role: 'user' | 'assistant', content, sources?, error? }
    dragDepth: 0,
    toastTimer: null,
  };

  const el = {
    topbar: document.getElementById("topbar"),
    stage: document.getElementById("stage"),
    docsToggle: document.getElementById("docsToggle"),
    docsToggleLabel: document.getElementById("docsToggleLabel"),
    pillDot: document.getElementById("pillDot"),
    docsPopover: document.getElementById("docsPopover"),
    popoverAddBtn: document.getElementById("popoverAddBtn"),
    popoverList: document.getElementById("popoverList"),
    newChatBtn: document.getElementById("newChatBtn"),
    emptyState: document.getElementById("emptyState"),
    uploadZone: document.getElementById("uploadZone"),
    loadSampleBtn: document.getElementById("loadSampleBtn"),
    emptyUploadStatus: document.getElementById("emptyUploadStatus"),
    readyState: document.getElementById("readyState"),
    readyBadgeText: document.getElementById("readyBadgeText"),
    readyTitle: document.getElementById("readyTitle"),
    readyDocs: document.getElementById("readyDocs"),
    thread: document.getElementById("thread"),
    toast: document.getElementById("toast"),
    chatForm: document.getElementById("chatForm"),
    attachBtn: document.getElementById("attachBtn"),
    messageInput: document.getElementById("messageInput"),
    sendBtn: document.getElementById("sendBtn"),
    fileInput: document.getElementById("fileInput"),
    sourceModalBackdrop: document.getElementById("sourceModalBackdrop"),
    sourceModalTitle: document.getElementById("sourceModalTitle"),
    sourceModalBody: document.getElementById("sourceModalBody"),
    sourceModalLink: document.getElementById("sourceModalLink"),
    sourceModalClose: document.getElementById("sourceModalClose"),
    dropOverlay: document.getElementById("dropOverlay"),
  };

  function escapeHtml(text) {
    return String(text ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatInline(text) {
    let out = escapeHtml(text);
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    return out;
  }

  function renderMarkdown(raw) {
    const src = String(raw || "").replace(/\r\n/g, "\n");
    const blocks = [];
    const lines = src.split("\n");
    let para = [];
    let listType = null;
    let listItems = [];
    let inCode = false;
    let codeLines = [];

    const flushPara = () => {
      if (para.length) {
        blocks.push(`<p>${para.map(formatInline).join("<br>")}</p>`);
        para = [];
      }
    };

    const flushList = () => {
      if (listItems.length) {
        const tag = listType === "ol" ? "ol" : "ul";
        blocks.push(`<${tag}>${listItems.map((i) => `<li>${formatInline(i)}</li>`).join("")}</${tag}>`);
        listItems = [];
        listType = null;
      }
    };

    for (const line of lines) {
      if (line.trim().startsWith("```")) {
        if (inCode) {
          blocks.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
          codeLines = [];
          inCode = false;
        } else {
          flushPara();
          flushList();
          inCode = true;
        }
        continue;
      }

      if (inCode) {
        codeLines.push(line);
        continue;
      }

      const trimmed = line.trim();
      if (!trimmed) {
        flushPara();
        flushList();
        continue;
      }

      const ul = trimmed.match(/^[-*•]\s+(.*)$/);
      const ol = trimmed.match(/^\d+[.)]\s+(.*)$/);
      if (ul) {
        flushPara();
        if (listType && listType !== "ul") flushList();
        listType = "ul";
        listItems.push(ul[1]);
      } else if (ol) {
        flushPara();
        if (listType && listType !== "ol") flushList();
        listType = "ol";
        listItems.push(ol[1]);
      } else {
        flushList();
        para.push(trimmed);
      }
    }

    if (inCode && codeLines.length) {
      blocks.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
    }
    flushPara();
    flushList();
    return blocks.join("");
  }

  function showToast(message, isError = false) {
    clearTimeout(state.toastTimer);
    if (!message) {
      el.toast.hidden = true;
      return;
    }
    el.toast.textContent = message;
    el.toast.classList.toggle("is-error", isError);
    el.toast.hidden = false;
    state.toastTimer = setTimeout(() => {
      el.toast.hidden = true;
    }, 3600);
  }

  function resizeInput() {
    el.messageInput.style.height = "auto";
    el.messageInput.style.height = `${Math.min(el.messageInput.scrollHeight, 150)}px`;
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      el.stage.scrollTop = el.stage.scrollHeight;
    });
  }

  function updateComposerState() {
    const hasDocs = state.docs.length > 0;
    const isBusy = state.uploadingCount > 0;
    el.messageInput.disabled = !hasDocs;
    if (!hasDocs) {
      el.messageInput.placeholder = isBusy ? "Indexing document…" : "Upload a document to begin…";
    } else {
      el.messageInput.placeholder = "Ask anything about your documents…";
    }
    el.sendBtn.disabled = !hasDocs || state.isSending || !el.messageInput.value.trim();
  }

  function renderViews() {
    const hasDocs = state.docs.length > 0;
    const hasMessages = state.messages.length > 0;
    const isBusy = state.uploadingCount > 0;

    // Header pill
    el.pillDot.classList.toggle("is-ready", hasDocs && !isBusy);
    el.pillDot.classList.toggle("is-busy", isBusy);
    if (isBusy) {
      el.docsToggleLabel.textContent = "Indexing…";
    } else if (!hasDocs) {
      el.docsToggleLabel.textContent = "Documents";
    } else {
      el.docsToggleLabel.textContent = `${state.docs.length} ${state.docs.length === 1 ? "file" : "files"}`;
    }

    el.newChatBtn.hidden = !hasMessages;
    el.loadSampleBtn.hidden = !state.hasSample;

    // Popover list
    if (!hasDocs && !isBusy) {
      el.popoverList.innerHTML = `<li class="popover-empty">No documents yet.</li>`;
    } else {
      const items = state.docs
        .map(
          (doc) => `
            <li class="popover-item">
              <div class="popover-item-main">
                <span class="popover-item-dot"></span>
                <span class="popover-item-name" title="${escapeHtml(doc.name)}">${escapeHtml(doc.name)}</span>
              </div>
              <button class="popover-remove" type="button" data-remove-id="${doc.id}" aria-label="Remove ${escapeHtml(doc.name)}">×</button>
            </li>
          `
        )
        .join("");
      const busyItem = isBusy
        ? `<li class="popover-item"><div class="popover-item-main"><span class="popover-item-dot is-busy"></span><span class="popover-item-name">Processing upload…</span></div></li>`
        : "";
      el.popoverList.innerHTML = items + busyItem;
    }

    // Center stage visibility
    el.emptyState.hidden = hasDocs || hasMessages;
    el.readyState.hidden = !hasDocs || hasMessages;
    el.thread.hidden = !hasMessages;

    if (hasDocs && !hasMessages) {
      el.readyBadgeText.textContent = isBusy ? "Adding files…" : "Ready";
      el.readyTitle.textContent =
        state.docs.length === 1
          ? `Ask anything about ${state.docs[0].name}`
          : `Ask anything about your ${state.docs.length} documents.`;
      el.readyDocs.innerHTML = state.docs
        .map((d) => `<span class="doc-chip">${escapeHtml(d.name)}</span>`)
        .join("");
    }

    updateComposerState();
  }

  function renderThread() {
    const aiIcon = `
      <span class="ai-avatar" aria-hidden="true">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
          <path d="M5 4.5C5 3.67 5.67 3 6.5 3H14l5 5v11.5c0 .83-.67 1.5-1.5 1.5h-11A1.5 1.5 0 0 1 5 19.5v-15Z" stroke="currentColor" stroke-width="2" stroke-linejoin="round" />
        </svg>
      </span>
    `;

    const html = state.messages
      .map((msg, idx) => {
        if (msg.role === "user") {
          return `<div class="msg msg-user"><div class="msg-user-bubble">${escapeHtml(msg.content)}</div></div>`;
        }
        if (msg.error) {
          return `<div class="msg msg-ai">${aiIcon}<div class="msg-ai-content"><div class="msg-error">${escapeHtml(msg.content)}</div></div></div>`;
        }
        const sourcesHtml =
          msg.sources && msg.sources.length
            ? `<div class="source-row">${msg.sources
                .map((s, sIdx) => {
                  const label = s.page ? `${s.filename} · p. ${s.page}` : s.filename;
                  return `<button type="button" class="source-chip" data-msg-idx="${idx}" data-src-idx="${sIdx}">${escapeHtml(label)}</button>`;
                })
                .join("")}</div>`
            : "";
        return `<div class="msg msg-ai">${aiIcon}<div class="msg-ai-content"><div class="msg-ai-text">${renderMarkdown(msg.content)}</div>${sourcesHtml}</div></div>`;
      })
      .join("");

    const typingHtml = state.isSending
      ? `<div class="msg msg-ai">${aiIcon}<div class="msg-ai-content"><div class="typing-dots" aria-label="Thinking"><span></span><span></span><span></span></div></div></div>`
      : "";

    el.thread.innerHTML = html + typingHtml;
    scrollToBottom();
  }

  async function fetchDocs() {
    try {
      const res = await fetch("/api/docs");
      const data = await res.json();
      state.docs = data.docs || [];
      state.hasSample = Boolean(data.has_sample);
      renderViews();
    } catch {
      showToast("Couldn't connect to the local server.", true);
    }
  }

  async function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;

    const hadDocs = state.docs.length > 0;
    state.uploadingCount += files.length;
    el.emptyUploadStatus.hidden = false;
    el.emptyUploadStatus.classList.remove("is-error");
    el.emptyUploadStatus.textContent =
      files.length === 1 ? `Preparing ${files[0].name}…` : `Preparing ${files.length} files…`;
    renderViews();

    let lastError = "";
    for (const file of files) {
      try {
        const buf = await file.arrayBuffer();
        const res = await fetch("/api/upload", {
          method: "POST",
          headers: {
            "Content-Type": file.type || "application/octet-stream",
            "X-Filename": encodeURIComponent(file.name),
          },
          body: buf,
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || `Failed to upload ${file.name}.`);
        state.docs = data.docs || [];
        if (hadDocs) showToast(`Added ${file.name}`);
      } catch (err) {
        lastError = err.message;
        showToast(err.message, true);
      } finally {
        state.uploadingCount = Math.max(0, state.uploadingCount - 1);
        renderViews();
      }
    }

    el.fileInput.value = "";
    if (!state.docs.length && lastError) {
      el.emptyUploadStatus.classList.add("is-error");
      el.emptyUploadStatus.textContent = lastError;
    } else {
      el.emptyUploadStatus.hidden = true;
      if (state.docs.length) el.messageInput.focus();
    }
  }

  async function loadSample() {
    state.uploadingCount += 1;
    el.emptyUploadStatus.hidden = false;
    el.emptyUploadStatus.classList.remove("is-error");
    el.emptyUploadStatus.textContent = "Preparing sample handbook…";
    renderViews();

    try {
      const res = await fetch("/api/load-sample", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not load sample.");
      state.docs = data.docs || [];
      el.emptyUploadStatus.hidden = true;
      el.messageInput.focus();
    } catch (err) {
      el.emptyUploadStatus.classList.add("is-error");
      el.emptyUploadStatus.textContent = err.message;
    } finally {
      state.uploadingCount = Math.max(0, state.uploadingCount - 1);
      renderViews();
    }
  }

  async function removeDoc(docId) {
    try {
      const res = await fetch(`/api/docs/${docId}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not remove document.");
      state.docs = data.docs || [];
      if (!state.docs.length) {
        state.messages = [];
        renderThread();
      }
      renderViews();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function sendMessage() {
    const text = el.messageInput.value.trim();
    if (!text || state.isSending || !state.docs.length) return;

    const history = state.messages
      .filter((m) => !m.error)
      .map((m) => ({ role: m.role, content: m.content }));

    state.messages.push({ role: "user", content: text });
    el.messageInput.value = "";
    resizeInput();
    state.isSending = true;
    renderViews();
    renderThread();

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 409) {
          await fetchDocs();
        }
        throw new Error(data.error || "Could not generate an answer.");
      }
      state.messages.push({
        role: "assistant",
        content: data.reply,
        sources: data.sources || [],
      });
    } catch (err) {
      state.messages.push({
        role: "assistant",
        content: err.message,
        error: true,
      });
    } finally {
      state.isSending = false;
      renderViews();
      renderThread();
      el.messageInput.focus();
    }
  }

  function openSourceModal(source) {
    const title = source.page ? `${source.filename} — Page ${source.page}` : source.filename;
    el.sourceModalTitle.textContent = title;
    el.sourceModalBody.textContent = source.excerpt || "";
    const href = source.doc_id
      ? `/api/docs/${source.doc_id}/file${source.page ? `#page=${source.page}` : ""}`
      : "#";
    el.sourceModalLink.href = href;
    el.sourceModalLink.hidden = !source.doc_id;
    el.sourceModalBackdrop.hidden = false;
  }

  function closeSourceModal() {
    el.sourceModalBackdrop.hidden = true;
  }

  function setPopover(open) {
    el.docsPopover.hidden = !open;
    el.docsToggle.setAttribute("aria-expanded", String(open));
  }

  // Events
  el.stage.addEventListener("scroll", () => {
    el.topbar.classList.toggle("is-scrolled", el.stage.scrollTop > 8);
  });

  el.uploadZone.addEventListener("click", () => el.fileInput.click());
  el.attachBtn.addEventListener("click", () => el.fileInput.click());
  el.popoverAddBtn.addEventListener("click", () => {
    setPopover(false);
    el.fileInput.click();
  });
  el.fileInput.addEventListener("change", () => uploadFiles(el.fileInput.files));
  el.loadSampleBtn.addEventListener("click", loadSample);

  el.docsToggle.addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = el.docsPopover.hidden;
    setPopover(willOpen);
    if (willOpen) fetchDocs();
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) fetchDocs();
  });

  el.newChatBtn.addEventListener("click", () => {
    state.messages = [];
    renderThread();
    renderViews();
    el.messageInput.focus();
  });

  el.chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage();
  });

  el.messageInput.addEventListener("input", () => {
    resizeInput();
    updateComposerState();
  });

  el.messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  document.addEventListener("click", (e) => {
    if (!el.docsPopover.hidden && !e.target.closest("#docsPopover") && !e.target.closest("#docsToggle")) {
      setPopover(false);
    }

    const removeBtn = e.target.closest("[data-remove-id]");
    if (removeBtn) {
      removeDoc(removeBtn.dataset.removeId);
      return;
    }

    const srcChip = e.target.closest("[data-src-idx]");
    if (srcChip) {
      const msg = state.messages[Number(srcChip.dataset.msgIdx)];
      const src = msg && msg.sources && msg.sources[Number(srcChip.dataset.srcIdx)];
      if (src) openSourceModal(src);
    }
  });

  el.sourceModalClose.addEventListener("click", closeSourceModal);
  el.sourceModalBackdrop.addEventListener("click", (e) => {
    if (e.target === el.sourceModalBackdrop) closeSourceModal();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!el.sourceModalBackdrop.hidden) closeSourceModal();
      else if (!el.docsPopover.hidden) setPopover(false);
    }
  });

  // Global drag-and-drop
  window.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types).includes("Files")) return;
    e.preventDefault();
    state.dragDepth += 1;
    el.dropOverlay.hidden = false;
  });

  window.addEventListener("dragover", (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types).includes("Files")) return;
    e.preventDefault();
  });

  window.addEventListener("dragleave", (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types).includes("Files")) return;
    state.dragDepth = Math.max(0, state.dragDepth - 1);
    if (state.dragDepth === 0) el.dropOverlay.hidden = true;
  });

  window.addEventListener("drop", (e) => {
    e.preventDefault();
    state.dragDepth = 0;
    el.dropOverlay.hidden = true;
    if (e.dataTransfer && e.dataTransfer.files.length) {
      uploadFiles(e.dataTransfer.files);
    }
  });

  // Init
  fetchDocs();
})();
