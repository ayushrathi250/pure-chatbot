/* Embeddable Pure Technology AI Assistant Widget */
(function () {
  if (window.__PT_WIDGET_LOADED__) return;
  window.__PT_WIDGET_LOADED__ = true;

  const currentScript = document.currentScript;
  const scriptOrigin = currentScript && currentScript.src
    ? new URL(currentScript.src).origin
    : window.location.origin;

  const API_URL = (currentScript && currentScript.getAttribute("data-api")) || `${scriptOrigin}/api/chat`;
  const CSS_URL = (currentScript && currentScript.getAttribute("data-css")) || `${scriptOrigin}/widget/widget.css`;
  const AUTO_OPEN = (currentScript && currentScript.getAttribute("data-open")) === "true";

  if (!document.querySelector(`link[href="${CSS_URL}"]`)) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = CSS_URL;
    document.head.appendChild(link);
  }

  let sessionId = null;
  try {
    sessionId = sessionStorage.getItem("pt_chat_session_id");
  } catch (_) {}

  const STARTER_CHIPS = [
    "Do you build voice bots?",
    "Which industries do you work with?",
    "Where are you located?",
    "Are you hiring?",
    "What certifications do you hold?",
  ];

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatSafeMarkdown(text) {
    let html = escapeHtml(text);
    // Bold **text**
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    // Auto-link https URLs safely
    html = html.replace(/(https?:\/\/[^\s<]+)/g, function (url) {
      const clean = url.replace(/[.,;:)]+$/, "");
      const tail = url.slice(clean.length);
      return `<a href="${clean}" target="_blank" rel="noopener noreferrer">${clean}</a>${tail}`;
    });
    // Email mailto links
    html = html.replace(/([a-zA-Z0-9._%+-]+@puretechnology\.in)/g, '<a href="mailto:$1">$1</a>');
    // Line breaks
    html = html.replace(/\n/g, "<br>");
    return html;
  }

  // Build DOM
  const launcher = document.createElement("button");
  launcher.className = "pt-widget-launcher";
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Open Pure Technology AI Assistant");
  launcher.innerHTML =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>' +
    "<span>Ask Pure Tech AI</span>";

  const panel = document.createElement("section");
  panel.className = "pt-widget-panel";
  panel.setAttribute("aria-label", "Pure Technology AI Assistant");
  panel.innerHTML = `
    <div class="pt-header">
      <div class="pt-header-info">
        <div class="pt-avatar">PT</div>
        <div>
          <div class="pt-title">Pure Technology Assistant</div>
          <div class="pt-subtitle">Verified answers from puretechnology.in</div>
        </div>
      </div>
      <button type="button" class="pt-close-btn" aria-label="Close chat">&times;</button>
    </div>
    <div class="pt-messages" id="pt-messages"></div>
    <div class="pt-chips" id="pt-chips"></div>
    <form class="pt-input-bar" id="pt-form">
      <input type="text" class="pt-input" id="pt-input" placeholder="Ask about services, voice bots, offices, jobs..." maxlength="600" autocomplete="off" />
      <button type="submit" class="pt-send-btn" id="pt-send">Send</button>
    </form>
    <div class="pt-footnote">Grounded strictly in Pure Technology's published info · No made-up quotes</div>
  `;

  document.body.appendChild(launcher);
  document.body.appendChild(panel);

  const messagesEl = panel.querySelector("#pt-messages");
  const chipsEl = panel.querySelector("#pt-chips");
  const formEl = panel.querySelector("#pt-form");
  const inputEl = panel.querySelector("#pt-input");
  const sendBtn = panel.querySelector("#pt-send");
  const closeBtn = panel.querySelector(".pt-close-btn");

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function appendUserMessage(text) {
    const div = document.createElement("div");
    div.className = "pt-msg pt-msg-user";
    div.textContent = text;
    messagesEl.appendChild(div);
    scrollToBottom();
  }

  function appendBotMessage(data) {
    const div = document.createElement("div");
    div.className = "pt-msg pt-msg-bot";
    let inner = `<div>${formatSafeMarkdown(data.answer)}</div>`;

    if (data.cta && data.cta.url) {
      inner += `<a class="pt-cta-btn" href="${escapeHtml(data.cta.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(data.cta.label || "Contact Our Team")}</a>`;
    }
    if (Array.isArray(data.sources) && data.sources.length > 0) {
      inner += '<div class="pt-sources">';
      data.sources.forEach(function (src) {
        if (!src || !src.url) return;
        const pillText = src.title ? `Read more: ${src.title}` : (src.label || src.url);
        inner += `<a class="pt-source-pill" href="${escapeHtml(src.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(src.url)}">${escapeHtml(pillText)}</a>`;
      });
      inner += "</div>";
    }
    div.innerHTML = inner;
    messagesEl.appendChild(div);
    scrollToBottom();
  }

  function appendTyping() {
    const div = document.createElement("div");
    div.className = "pt-msg pt-msg-bot";
    div.innerHTML = '<div class="pt-typing"><span></span><span></span><span></span></div>';
    messagesEl.appendChild(div);
    scrollToBottom();
    return div;
  }

  // Initial welcome message
  appendBotMessage({
    answer:
      "Hi! I'm Pure Technology's AI assistant. Ask me about our **AI & voice bots**, **industries**, **office locations**, **certifications**, **case studies**, or **open roles**.",
    sources: [{ url: "https://puretechnology.in", label: "puretechnology.in" }],
  });

  STARTER_CHIPS.forEach(function (q) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pt-chip";
    btn.textContent = q;
    btn.addEventListener("click", function () {
      sendMessage(q);
    });
    chipsEl.appendChild(btn);
  });

  async function sendMessage(text) {
    const msg = (text || "").trim();
    if (!msg || sendBtn.disabled) return;
    appendUserMessage(msg);
    inputEl.value = "";
    sendBtn.disabled = true;
    const typingEl = appendTyping();

    try {
      const resp = await fetch(API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg, session_id: sessionId }),
      });
      const data = await resp.json();
      if (data.session_id) {
        sessionId = data.session_id;
        try {
          sessionStorage.setItem("pt_chat_session_id", sessionId);
        } catch (_) {}
      }
      typingEl.remove();
      appendBotMessage(data);
    } catch (_) {
      typingEl.remove();
      appendBotMessage({
        answer:
          "Sorry, I couldn't reach the assistant server right now. Please contact Pure Technology at contact@puretechnology.in or +91 99701 11283.",
        sources: [],
      });
    } finally {
      sendBtn.disabled = false;
      inputEl.focus();
    }
  }

  formEl.addEventListener("submit", function (e) {
    e.preventDefault();
    sendMessage(inputEl.value);
  });

  function toggle(forceOpen) {
    const willOpen = typeof forceOpen === "boolean" ? forceOpen : !panel.classList.contains("pt-open");
    panel.classList.toggle("pt-open", willOpen);
    if (willOpen) setTimeout(() => inputEl.focus(), 160);
  }

  launcher.addEventListener("click", () => toggle());
  closeBtn.addEventListener("click", () => toggle(false));

  if (AUTO_OPEN) toggle(true);
})();
