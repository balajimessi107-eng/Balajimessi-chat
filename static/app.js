const MAX_FILES = 5;
const MAX_FILE_BYTES = 10 * 1024 * 1024;

const state = {
  conversationId: null,
  conversations: [],
  health: null,
  abortController: null,
  pendingAttachments: [],
  clientId: getOrCreateClientId(),
  settings: loadLocalSettings(),
};

const els = {
  sidebar: document.getElementById("sidebar"),
  openSidebarBtn: document.getElementById("openSidebarBtn"),
  closeSidebarBtn: document.getElementById("closeSidebarBtn"),
  newChatBtn: document.getElementById("newChatBtn"),
  conversationList: document.getElementById("conversationList"),
  chatTitle: document.getElementById("chatTitle"),
  providerBadge: document.getElementById("providerBadge"),
  demoBanner: document.getElementById("demoBanner"),
  bannerSettingsBtn: document.getElementById("bannerSettingsBtn"),
  messagesContainer: document.getElementById("messagesContainer"),
  welcomeState: document.getElementById("welcomeState"),
  attachmentPreview: document.getElementById("attachmentPreview"),
  chatForm: document.getElementById("chatForm"),
  fileInput: document.getElementById("fileInput"),
  attachBtn: document.getElementById("attachBtn"),
  messageInput: document.getElementById("messageInput"),
  sendBtn: document.getElementById("sendBtn"),
  themeToggleBtn: document.getElementById("themeToggleBtn"),
  openSettingsBtn: document.getElementById("openSettingsBtn"),
  logoutBtn: document.getElementById("logoutBtn"),
  settingsModal: document.getElementById("settingsModal"),
  closeSettingsBtn: document.getElementById("closeSettingsBtn"),
  settingsForm: document.getElementById("settingsForm"),
  providerSelect: document.getElementById("providerSelect"),
  modelInput: document.getElementById("modelInput"),
  apiKeyInput: document.getElementById("apiKeyInput"),
  systemPromptInput: document.getElementById("systemPromptInput"),
  resetSettingsBtn: document.getElementById("resetSettingsBtn"),
  authOverlay: document.getElementById("authOverlay"),
  authForm: document.getElementById("authForm"),
  authPasswordInput: document.getElementById("authPasswordInput"),
  authError: document.getElementById("authError"),
};

function getOrCreateClientId() {
  const existing = localStorage.getItem("chatbot_client_id");
  if (existing) return existing;
  const created =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `client-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  localStorage.setItem("chatbot_client_id", created);
  return created;
}

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("X-Client-Id", state.clientId);
  const res = await fetch(url, { ...options, headers });
  if (res.status === 401 && url !== "/api/auth/login") {
    showAuthOverlay();
  }
  return res;
}

function showAuthOverlay(message = "") {
  if (message) {
    els.authError.textContent = message;
    els.authError.classList.remove("hidden");
  } else {
    els.authError.classList.add("hidden");
  }
  els.authOverlay.classList.remove("hidden");
  els.authPasswordInput.focus();
}

function hideAuthOverlay() {
  els.authOverlay.classList.add("hidden");
  els.authError.classList.add("hidden");
  els.authPasswordInput.value = "";
}

function loadLocalSettings() {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem("chatbot_settings") || "{}");
  } catch {
    saved = {};
  }
  return {
    provider: saved.provider || "auto",
    model: saved.model || "",
    systemPrompt: saved.systemPrompt || "",
    apiKey: sessionStorage.getItem("chatbot_api_key") || "",
  };
}

function saveLocalSettings(next) {
  state.settings = next;
  localStorage.setItem(
    "chatbot_settings",
    JSON.stringify({
      provider: next.provider,
      model: next.model,
      systemPrompt: next.systemPrompt,
    })
  );
  if (next.apiKey) {
    sessionStorage.setItem("chatbot_api_key", next.apiKey);
  } else {
    sessionStorage.removeItem("chatbot_api_key");
  }
}

function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderInlineMarkdown(escaped) {
  let out = escaped;
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  out = out.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
  );
  return out;
}

function renderMarkdown(rawText) {
  const parts = rawText.split(/```([^\n]*)\n([\s\S]*?)```/g);
  const fragments = [];

  for (let i = 0; i < parts.length; i += 3) {
    const prose = parts[i] || "";
    const lang = (parts[i + 1] || "").trim();
    const code = parts[i + 2];

    if (prose.trim()) {
      const blocks = prose.trim().split(/\n{2,}/);
      for (const block of blocks) {
        const lines = block.split("\n");
        const isBullet = lines.every((l) => /^\s*[-*]\s+/.test(l));
        const isOrdered = lines.every((l) => /^\s*\d+\.\s+/.test(l));

        if (isBullet) {
          const items = lines
            .map((l) => `<li>${renderInlineMarkdown(escapeHtml(l.replace(/^\s*[-*]\s+/, "")))}</li>`)
            .join("");
          fragments.push(`<ul>${items}</ul>`);
        } else if (isOrdered) {
          const items = lines
            .map((l) => `<li>${renderInlineMarkdown(escapeHtml(l.replace(/^\s*\d+\.\s+/, "")))}</li>`)
            .join("");
          fragments.push(`<ol>${items}</ol>`);
        } else {
          const htmlLines = lines.map((l) => {
            const heading = l.match(/^(#{1,3})\s+(.*)$/);
            if (heading) {
              const level = Math.min(heading[1].length + 2, 5);
              return `<h${level}>${renderInlineMarkdown(escapeHtml(heading[2]))}</h${level}>`;
            }
            return renderInlineMarkdown(escapeHtml(l));
          });
          fragments.push(`<p>${htmlLines.join("<br />")}</p>`);
        }
      }
    }

    if (typeof code === "string") {
      const label = escapeHtml(lang || "code");
      const escapedCode = escapeHtml(code.replace(/\n$/, ""));
      fragments.push(
        `<div class="code-block-wrap">
          <div class="code-block-header">
            <span>${label}</span>
            <button type="button" class="copy-code-btn">Copy</button>
          </div>
          <pre><code>${escapedCode}</code></pre>
        </div>`
      );
    }
  }

  return fragments.join("") || `<p>${escapeHtml(rawText)}</p>`;
}

function effectiveProviderLabel() {
  if (!state.health) return "Checking...";
  let provider = state.settings.provider;
  if (provider === "auto") {
    if (state.settings.apiKey) {
      if (state.settings.apiKey.startsWith("sk-ant-")) {
        provider = "claude";
      } else {
        provider = state.settings.apiKey.startsWith("sk-") ? "openai" : "gemini";
      }
    } else {
      provider = state.health.active_provider;
    }
  }
  const model = state.settings.model || state.health.models[provider] || "default";
  return { provider, model };
}

function refreshProviderStatus() {
  const info = effectiveProviderLabel();
  if (typeof info === "string") {
    els.providerBadge.textContent = info;
    return;
  }
  const labelMap = {
    gemini: "Gemini",
    openai: "OpenAI",
    claude: "Claude",
    demo: "Demo Mode",
  };
  els.providerBadge.textContent = `${labelMap[info.provider] || info.provider} · ${info.model}`;
  els.providerBadge.classList.toggle("live", info.provider !== "demo");
  els.demoBanner.classList.toggle("hidden", info.provider !== "demo");
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

function renderPendingAttachments() {
  els.attachmentPreview.innerHTML = "";
  if (state.pendingAttachments.length === 0) {
    els.attachmentPreview.classList.add("hidden");
    return;
  }
  els.attachmentPreview.classList.remove("hidden");

  state.pendingAttachments.forEach((att, idx) => {
    const chip = document.createElement("div");
    chip.className = "att-chip";

    if (att.content_type.startsWith("image/") && att.previewUrl) {
      const img = document.createElement("img");
      img.className = "att-chip-thumb";
      img.src = att.previewUrl;
      img.alt = att.filename;
      chip.appendChild(img);
    }

    const info = document.createElement("div");
    info.className = "att-chip-info";
    const nameEl = document.createElement("span");
    nameEl.className = "att-chip-name";
    nameEl.textContent = att.filename;
    const sizeEl = document.createElement("span");
    sizeEl.className = "att-chip-size";
    sizeEl.textContent = formatBytes(att.size);
    info.appendChild(nameEl);
    info.appendChild(sizeEl);

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "att-chip-remove";
    removeBtn.textContent = "✕";
    removeBtn.title = "Remove attachment";
    removeBtn.addEventListener("click", () => {
      state.pendingAttachments.splice(idx, 1);
      renderPendingAttachments();
    });

    chip.appendChild(info);
    chip.appendChild(removeBtn);
    els.attachmentPreview.appendChild(chip);
  });
}

async function addFiles(fileList) {
  const files = Array.from(fileList || []);
  for (const file of files) {
    if (state.pendingAttachments.length >= MAX_FILES) {
      alert(`You can attach up to ${MAX_FILES} files per message.`);
      break;
    }
    if (file.size > MAX_FILE_BYTES) {
      alert(`${file.name} is larger than 10 MB.`);
      continue;
    }
    const dataUrl = await readFileAsDataUrl(file);
    const commaIdx = dataUrl.indexOf(",");
    const base64 = commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl;
    const contentType = file.type || "application/octet-stream";
    state.pendingAttachments.push({
      filename: file.name,
      content_type: contentType,
      size: file.size,
      data_base64: base64,
      previewUrl: contentType.startsWith("image/") ? dataUrl : null,
    });
  }
  renderPendingAttachments();
}

function renderMessageAttachments(container, attachments) {
  if (!attachments || attachments.length === 0) return;
  const wrap = document.createElement("div");
  wrap.className = "msg-attachments";

  for (const att of attachments) {
    const src = att.url || att.previewUrl;
    const isImage = (att.content_type || "").startsWith("image/") && src;
    if (isImage) {
      const link = document.createElement("a");
      link.href = src;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const img = document.createElement("img");
      img.className = "msg-attachment-img";
      img.src = src;
      img.alt = att.filename || "Uploaded photo";
      link.appendChild(img);
      wrap.appendChild(link);
    } else {
      const fileChip = document.createElement("a");
      fileChip.className = "msg-attachment-file";
      if (src) {
        fileChip.href = src;
        fileChip.target = "_blank";
        fileChip.rel = "noopener noreferrer";
      }
      fileChip.textContent = `📄 ${att.filename || "file"}`;
      wrap.appendChild(fileChip);
    }
  }
  container.appendChild(wrap);
}

function appendMessageElement(
  role,
  content,
  { attachments = [], streaming = false, error = false } = {}
) {
  els.welcomeState.classList.add("hidden");
  const row = document.createElement("div");
  row.className = `message-row ${role}`;

  const meta = document.createElement("div");
  meta.className = "message-meta";

  const avatar = document.createElement("span");
  avatar.className = "message-avatar";
  avatar.textContent = role === "user" ? "Y" : "✦";

  const roleEl = document.createElement("span");
  roleEl.className = "message-role";
  roleEl.textContent = role === "user" ? "You" : "balajimessi chat";

  meta.appendChild(avatar);
  meta.appendChild(roleEl);

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  if (error) bubble.classList.add("error");
  if (streaming) bubble.classList.add("typing-cursor");

  if (role === "user") {
    renderMessageAttachments(bubble, attachments);
    if (content) {
      const textEl = document.createElement("div");
      textEl.textContent = content;
      bubble.appendChild(textEl);
    }
  } else {
    bubble.innerHTML = content ? renderMarkdown(content) : "";
    const copyMsgBtn = document.createElement("button");
    copyMsgBtn.type = "button";
    copyMsgBtn.className = "msg-copy-btn";
    copyMsgBtn.textContent = "Copy";
    copyMsgBtn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(bubble.innerText.trim());
      copyMsgBtn.textContent = "Copied";
      setTimeout(() => {
        copyMsgBtn.textContent = "Copy";
      }, 1400);
    });
    meta.appendChild(copyMsgBtn);
  }

  row.appendChild(meta);
  row.appendChild(bubble);
  els.messagesContainer.appendChild(row);
  scrollToBottom();
  return bubble;
}

function scrollToBottom() {
  els.messagesContainer.scrollTop = els.messagesContainer.scrollHeight;
}

function clearMessagesView() {
  const rows = els.messagesContainer.querySelectorAll(".message-row");
  rows.forEach((r) => r.remove());
  els.welcomeState.classList.remove("hidden");
}

async function fetchHealth() {
  const res = await apiFetch("/api/health");
  state.health = await res.json();
  if (!state.settings.systemPrompt && state.health.default_system_prompt) {
    state.settings.systemPrompt = state.health.default_system_prompt;
  }
  els.logoutBtn.classList.toggle("hidden", !state.health.auth_required);
  refreshProviderStatus();
  return state.health;
}

async function fetchConversations() {
  const res = await apiFetch("/api/conversations");
  if (!res.ok) return;
  const data = await res.json();
  state.conversations = data.conversations || [];
  renderConversationList();
}

function renderConversationList() {
  els.conversationList.innerHTML = "";
  for (const conv of state.conversations) {
    const item = document.createElement("div");
    item.className = "conv-item";
    if (conv.id === state.conversationId) {
      item.classList.add("active");
    }

    const title = document.createElement("span");
    title.className = "conv-title";
    title.textContent = conv.title;

    const del = document.createElement("button");
    del.className = "conv-delete";
    del.type = "button";
    del.title = "Delete chat";
    del.textContent = "✕";
    del.addEventListener("click", async (e) => {
      e.stopPropagation();
      await deleteConversation(conv.id);
    });

    item.appendChild(title);
    item.appendChild(del);
    item.addEventListener("click", () => {
      loadConversation(conv.id);
      els.sidebar.classList.remove("open");
    });
    els.conversationList.appendChild(item);
  }
}

async function loadConversation(conversationId) {
  const res = await apiFetch(`/api/conversations/${conversationId}`);
  if (!res.ok) return;
  const conv = await res.json();
  state.conversationId = conv.id;
  els.chatTitle.textContent = conv.title;
  clearMessagesView();
  for (const msg of conv.messages || []) {
    appendMessageElement(msg.role, msg.content, { attachments: msg.attachments || [] });
  }
  renderConversationList();
}

async function deleteConversation(conversationId) {
  const res = await apiFetch(`/api/conversations/${conversationId}`, { method: "DELETE" });
  if (!res.ok) return;
  if (state.conversationId === conversationId) {
    startNewChat();
  }
  await fetchConversations();
}

function startNewChat() {
  if (state.abortController) {
    state.abortController.abort();
  }
  state.conversationId = null;
  els.chatTitle.textContent = "New Chat";
  clearMessagesView();
  renderConversationList();
  els.messageInput.focus();
}

function setStreamingUI(active) {
  els.sendBtn.textContent = active ? "Stop ■" : "Send ↑";
  els.sendBtn.classList.toggle("streaming", active);
}

async function sendMessage(text, attachments = []) {
  const trimmed = text.trim();
  if (!trimmed && attachments.length === 0) return;

  appendMessageElement("user", trimmed, { attachments });
  const assistantBubble = appendMessageElement("assistant", "", { streaming: true });

  const controller = new AbortController();
  state.abortController = controller;
  setStreamingUI(true);

  let accumulated = "";

  try {
    const res = await apiFetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        message: trimmed,
        attachments: attachments.map((a) => ({
          filename: a.filename,
          content_type: a.content_type,
          data_base64: a.data_base64,
        })),
        conversation_id: state.conversationId,
        provider: state.settings.provider,
        model: state.settings.model || null,
        system_prompt: state.settings.systemPrompt || null,
        api_key: state.settings.apiKey || null,
      }),
    });

    if (!res.ok || !res.body) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Request failed (${res.status})`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        const lines = frame.split("\n");
        let eventName = "message";
        let dataRaw = "";

        for (const line of lines) {
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataRaw += line.slice(5).trim();
          }
        }
        if (!dataRaw) continue;
        const payload = JSON.parse(dataRaw);

        if (eventName === "meta") {
          state.conversationId = payload.conversation_id;
          els.chatTitle.textContent = payload.title || "New Chat";
        } else if (eventName === "delta") {
          accumulated += payload.text || "";
          assistantBubble.innerHTML = renderMarkdown(accumulated);
          scrollToBottom();
        } else if (eventName === "error") {
          throw new Error(payload.detail || "Provider error");
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      if (!accumulated) {
        assistantBubble.textContent = "(Stopped)";
      }
    } else {
      assistantBubble.classList.add("error");
      assistantBubble.textContent = `Error: ${err.message}`;
    }
  } finally {
    assistantBubble.classList.remove("typing-cursor");
    state.abortController = null;
    setStreamingUI(false);
    await fetchConversations();
  }
}

function openSettingsModal() {
  els.providerSelect.value = state.settings.provider;
  els.modelInput.value = state.settings.model;
  els.apiKeyInput.value = state.settings.apiKey;
  els.systemPromptInput.value =
    state.settings.systemPrompt || state.health?.default_system_prompt || "";
  els.settingsModal.classList.remove("hidden");
}

function closeSettingsModal() {
  els.settingsModal.classList.add("hidden");
}

function autoResizeInput() {
  els.messageInput.style.height = "auto";
  els.messageInput.style.height = `${Math.min(els.messageInput.scrollHeight, 180)}px`;
}

// Event wiring
els.fileInput.addEventListener("change", async () => {
  if (els.fileInput.files?.length) {
    await addFiles(els.fileInput.files);
    els.fileInput.value = "";
  }
});

els.messageInput.addEventListener("paste", async (e) => {
  const items = e.clipboardData?.items;
  if (!items) return;
  const files = [];
  for (const item of items) {
    if (item.kind === "file") {
      const f = item.getAsFile();
      if (f) files.push(f);
    }
  }
  if (files.length > 0) {
    e.preventDefault();
    await addFiles(files);
  }
});

els.chatForm.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.chatForm.classList.add("drag-over");
});

els.chatForm.addEventListener("dragleave", () => {
  els.chatForm.classList.remove("drag-over");
});

els.chatForm.addEventListener("drop", async (e) => {
  e.preventDefault();
  els.chatForm.classList.remove("drag-over");
  if (e.dataTransfer?.files?.length) {
    await addFiles(e.dataTransfer.files);
  }
});

els.chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (state.abortController) {
    state.abortController.abort();
    return;
  }
  const text = els.messageInput.value;
  const attachments = state.pendingAttachments.slice();
  if (!text.trim() && attachments.length === 0) return;
  els.messageInput.value = "";
  state.pendingAttachments = [];
  renderPendingAttachments();
  autoResizeInput();
  await sendMessage(text, attachments);
});

els.messageInput.addEventListener("input", autoResizeInput);
els.messageInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    els.chatForm.requestSubmit();
  }
});

els.messagesContainer.addEventListener("click", async (e) => {
  const starter = e.target.closest(".starter-card");
  if (starter) {
    const prompt = starter.getAttribute("data-prompt");
    if (prompt) await sendMessage(prompt);
    return;
  }

  const copyBtn = e.target.closest(".copy-code-btn");
  if (copyBtn) {
    const code = copyBtn.closest(".code-block-wrap")?.querySelector("code")?.textContent || "";
    await navigator.clipboard.writeText(code);
    copyBtn.textContent = "Copied";
    setTimeout(() => {
      copyBtn.textContent = "Copy";
    }, 1400);
  }
});

els.newChatBtn.addEventListener("click", () => {
  startNewChat();
  els.sidebar.classList.remove("open");
});

els.openSidebarBtn.addEventListener("click", () => els.sidebar.classList.add("open"));
els.closeSidebarBtn.addEventListener("click", () => els.sidebar.classList.remove("open"));

els.openSettingsBtn.addEventListener("click", openSettingsModal);
els.bannerSettingsBtn.addEventListener("click", openSettingsModal);
els.closeSettingsBtn.addEventListener("click", closeSettingsModal);
els.settingsModal.addEventListener("click", (e) => {
  if (e.target === els.settingsModal) closeSettingsModal();
});

els.settingsForm.addEventListener("submit", (e) => {
  e.preventDefault();
  saveLocalSettings({
    provider: els.providerSelect.value,
    model: els.modelInput.value.trim(),
    apiKey: els.apiKeyInput.value.trim(),
    systemPrompt: els.systemPromptInput.value.trim(),
  });
  refreshProviderStatus();
  closeSettingsModal();
});

els.resetSettingsBtn.addEventListener("click", () => {
  saveLocalSettings({
    provider: "auto",
    model: "",
    apiKey: "",
    systemPrompt: state.health?.default_system_prompt || "",
  });
  openSettingsModal();
  refreshProviderStatus();
});

els.authForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const password = els.authPasswordInput.value;
  if (!password) return;
  const res = await apiFetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (!res.ok) {
    showAuthOverlay("Incorrect password. Please try again.");
    return;
  }
  hideAuthOverlay();
  await fetchHealth();
  await fetchConversations();
});

els.logoutBtn.addEventListener("click", async () => {
  await apiFetch("/api/auth/logout", { method: "POST" });
  state.conversations = [];
  startNewChat();
  renderConversationList();
  showAuthOverlay();
});

function applyTheme(theme) {
  const normalized = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", normalized);
  localStorage.setItem("chatbot_theme", normalized);
  els.themeToggleBtn.textContent = normalized === "light" ? "🌙" : "☀️";
}

els.themeToggleBtn.addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(current === "dark" ? "light" : "dark");
});

(async function init() {
  applyTheme(localStorage.getItem("chatbot_theme") || "dark");
  const health = await fetchHealth();
  if (health.auth_required && !health.authenticated) {
    showAuthOverlay();
    return;
  }
  await fetchConversations();
})();
