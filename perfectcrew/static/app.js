// Perfect Crew Alpine.js App

window.__perfectCrewFolderCallbacks = {};

window.__perfectCrewOnFolderPicked = function (requestId, selectedPath) {
  const cb = window.__perfectCrewFolderCallbacks[requestId];
  if (cb) {
    delete window.__perfectCrewFolderCallbacks[requestId];
    cb(selectedPath);
  }
};

function pickNativeFolder() {
  return new Promise((resolve) => {
    const handler = window.webkit?.messageHandlers?.perfectcrew;
    if (!handler) {
      resolve(null);
      return;
    }
    const requestId = "dir_" + Math.random().toString(36).slice(2, 10);
    window.__perfectCrewFolderCallbacks[requestId] = resolve;
    handler.postMessage({ action: "pickFolder", requestId });
  });
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (_) {}
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}

const HIDDEN_USER_PREFIXES = [
  "Return only valid JSON matching this schema:",
  "Please provide the metrics in the requested JSON format only",
];

function extractHistoryText(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .filter((b) => b && typeof b === "object" && b.text)
      .map((b) => String(b.text))
      .join("\n");
  }
  return "";
}

function formatAssistantHistoryText(text) {
  const stripped = String(text || "").trim();
  if (!stripped.startsWith("{")) return stripped;
  try {
    const data = JSON.parse(stripped);
    if (!data || typeof data !== "object") return stripped;

    if (Array.isArray(data.pitch_points)) {
      const name = data.employee_name || "";
      const role = data.role_title || "";
      const points = data.pitch_points.map((p) => `- ${p}`).join("\n");
      const parts = [`Hi, I'm ${name} (${role}).`, points];
      if (data.permissions?.summary) parts.push(String(data.permissions.summary));
      return parts.join("\n\n");
    }
    if (typeof data.next_checkin_minutes === "number") {
      const mins = data.next_checkin_minutes;
      const when = mins >= 60 && mins % 60 === 0 ? `in ${mins / 60}h` : `in ${mins} min`;
      return data.reason
        ? `Scheduled next check-in (${when}): ${data.reason}`
        : `Scheduled next check-in (${when}).`;
    }
  } catch (_) {}
  return stripped;
}

// Perfect Crew stores both typed questions and automated prompts as user messages.
function describePrompt(content) {
  const labels = {
    "Automated Check-In": "Automated check-in",
    "Scheduled Reminder": "Scheduled reminder",
    "Automated Daily Blog Reminder": "Journal reminder",
    "Automated Resume": "Resumed task",
    "Automated Schedule Check": "Schedule request",
  };
  const header = content.match(/^\[([^\]—]+?)(?: — [^\]]+)?\]\s*/);
  let label;
  let preview = content;
  if (header && Object.hasOwn(labels, header[1])) {
    label = labels[header[1]];
    preview = content.slice(header[0].length).replace(/^You asked to be nudged now for:\s*/, "");
  } else if (content.startsWith("I have provided you the permissions. Please verify")) {
    label = "Day 1 kickoff";
    preview = content.split("\n")[0];
  } else if (content.startsWith("Hey, thanks for showing your interest in working with us.")) {
    label = "Interview brief";
    preview = content.match(/## Job Description\n([\s\S]*?)\n\n## Current Struggle/)?.[1] || content;
  }
  return label ? { label, preview } : null;
}

function historyToMessages(history, employeeId) {
  const messages = [];
  let activity = [];
  let scheduling = false;
  for (let i = 0; i < (history || []).length; i++) {
    const item = history[i];
    if (!item || typeof item !== "object") continue;
    const role = item.role;
    const type = item.type;
    const id = `m-${i}`;
    if (type === "function_call") {
      const name = item.name || "tool";
      const args = item.arguments || "{}";
      let summary = name;
      try {
        const parsed = JSON.parse(args);
        if (parsed && typeof parsed.intent === "string" && parsed.intent.trim()) {
          summary = `${name} — ${parsed.intent.trim()}`;
        }
      } catch (_) {}
      activity.push({ id, summary, content: args });
      continue;
    }
    if (!["assistant", "system", "user"].includes(role) && type !== "message") continue;
    const text = extractHistoryText(item.content);
    const images = role === "user" && Array.isArray(item.content)
      ? item.content
        .filter(part => part?.type === "input_image" && part.image_url?.startsWith("chat-images/"))
        .map(part => `/api/employees/${employeeId}/files/${part.image_url}`)
      : [];
    if (!text && !images.length) continue;
    const assistant = role !== "user" && role !== "system";
    const content = assistant ? formatAssistantHistoryText(text) : text;

    // Keep work in progress with its prompt until the final answer arrives.
    // The scheduler's follow-up exchange belongs to the completed check-in.
    if (!assistant) {
      scheduling = !images.length && role === "user" && messages.length > 0 && text.startsWith("[Automated Schedule Check");
      if (!images.length && role === "user" && HIDDEN_USER_PREFIXES.some((p) => text.startsWith(p))) continue;
    }
    if (item.phase === "commentary") {
      activity.push({ id, summary: "Progress update", content });
      continue;
    }
    if (scheduling) {
      activity.push({ id, summary: assistant ? "Next check-in" : "Schedule request", content });
      if (assistant) scheduling = false;
      continue;
    }
    if (!assistant && messages.length && activity.length) {
      messages.at(-1).activity.push(...activity);
      activity = [];
    }
    // A resume continues the previous prompt. Keep the interruption in Activity.
    const previous = messages.at(-1);
    if (!images.length && role === "user" && content.startsWith("[Automated Resume]") && previous?.role === "user") {
      previous.resumed = true;
      activity.push({ id, summary: "Resumed task", content });
      continue;
    }
    messages.push({
      id, role: assistant ? "assistant" : role, content, timestamp: item.timestamp || "", activity,
      images, prompt: role === "user" && !images.length ? describePrompt(content) : null,
    });
    activity = [];
  }
  if (activity.length && !messages.length) {
    messages.push({ id: "activity", role: "system", content: "Work in progress", activity });
  } else if (activity.length) {
    messages.at(-1).activity.push(...activity);
  }
  return messages;
}

const markdownReady = window.markdown.ready();

function parseMarkdown(text) {
  let src = String(text || "");
  if (!src.trim()) return "";
  if (src.includes("|")) {
    // md4c requires a blank line before a pipe table that directly follows a paragraph.
    src = src.replace(/(^[^|\n]+)\n([ \t]*\|)/gm, "$1\n\n$2");
  }
  const { ParseFlags } = window.markdown;
  return window.markdown
    .parse(src, {
      disableHeadlineAnchors: true,
      allowJSURIs: false,
      parseFlags:
        ParseFlags.COLLAPSE_WHITESPACE |
        ParseFlags.PERMISSIVE_URL_AUTO_LINKS |
        ParseFlags.NO_HTML |
        ParseFlags.TABLES |
        ParseFlags.STRIKETHROUGH |
        ParseFlags.TASK_LISTS,
    })
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>");
}

function enhanceRenderedMarkdown(el, employeeId) {
  for (const link of el.querySelectorAll("a[href]")) {
    const href = link.getAttribute("href") || "";
    if (/^https?:\/\//i.test(href)) {
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer");
    }
  }
  if (employeeId) {
    const baseFileUrl = `/api/employees/${employeeId}/files/blog/`;
    for (const img of el.querySelectorAll("img[src]")) {
      const src = img.getAttribute("src") || "";
      if (src && !/^(?:https?:\/\/|\/)/i.test(src)) {
        img.setAttribute("src", baseFileUrl + src);
      }
    }
  }
  for (const table of el.querySelectorAll("table")) {
    if (table.parentElement?.classList.contains("md-table-wrap")) continue;
    const wrap = document.createElement("div");
    wrap.className = "md-table-wrap";
    table.replaceWith(wrap);
    wrap.appendChild(table);
  }
}

document.addEventListener("alpine:init", () => {
  window.Alpine.directive(
    "markdown",
    (el, { expression }, { evaluateLater, effect }) => {
      const getValue = evaluateLater(expression);
      let renderSeq = 0;
      let lastKey = null;
      effect(() => {
        const employeeId = window.Alpine.$data(el)?.activeEmployee?.id || "";
        getValue(async (value) => {
          const key = `${employeeId}\0${value ?? ""}`;
          if (key === lastKey) return;
          const seq = ++renderSeq;
          await markdownReady;
          if (seq !== renderSeq) return;
          lastKey = key;
          el.innerHTML = parseMarkdown(value);
          enhanceRenderedMarkdown(el, employeeId);
        });
      });
    }
  );
});

const SCENES = [
  {
    id: "loft",
    name: "Office",
    spots: [
      [39, 53], [62, 59], [28, 41], [52, 74], [33, 66], [70, 44],
      [53, 36], [36, 44], [76, 58], [46, 61], [25, 55], [43, 79],
      [56, 54], [63, 40], [50, 46], [60, 71],
    ],
  },
  {
    id: "cove",
    name: "Beach",
    spots: [
      [39, 56], [55, 40], [26, 44], [58, 69], [33, 75], [68, 30],
      [47, 36], [65, 50], [24, 65], [49, 78], [32, 49], [58, 53],
      [21, 53], [39, 38], [45, 48], [45, 66],
    ],
  },
  {
    id: "grove",
    name: "Woods",
    spots: [
      [43, 58], [66, 42], [27, 43], [72, 57], [36, 77], [49, 33],
      [26, 64], [55, 70], [80, 41], [37, 39], [56, 50], [18, 48],
      [34, 53], [50, 47], [45, 73], [63, 61],
    ],
  },
  {
    id: "square",
    name: "Piazza",
    spots: [
      [44, 64], [63, 53], [29, 54], [69, 68], [36, 78], [78, 45],
      [52, 78], [24, 67], [47, 45], [60, 65], [68, 80], [39, 52],
      [54, 52], [74, 55], [34, 65], [63, 41],
    ],
  },
];

const ADD_DEFAULTS = {
  dir: { label: "", path: "", access_mode: "read" },
  mcp: { name: "", url: "", oauth: true },
  browser: { name: "", url: "" },
};

async function readChatImage(file) {
  if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
    throw new Error("Choose a PNG, JPEG, WebP or GIF image.");
  }
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`Couldn't read ${file.name}.`));
    reader.readAsDataURL(file);
  });
  const preview = new Image();
  preview.src = url;
  await preview.decode().catch(() => { throw new Error(`Couldn't open ${file.name} as an image.`); });
  return { url, name: file.name, size: file.size };
}

function chatTimeline(employeeId) {
  const key = "perfectcrew.chat." + employeeId;
  // Count visible messages, never raw history items such as tool calls.
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(key)); } catch (_) {}
  let read = saved?.read ?? 0;
  let rendered = null;
  let visible = false;
  let revision = 0;

  return {
    draggingImages: false,
    unreadAt: null,
    atBottom: true,
    newBelow: false,

    async syncTimeline(count, showChat) {
      const current = ++revision;
      const returning = !visible;
      visible = showChat && !document.hidden;
      if (!visible) return;
      await markdownReady;
      await this.$nextTick();
      await document.fonts.ready;
      const feed = this.$refs.feed;
      if (current !== revision || !feed?.clientHeight) return;
      const rows = feed.querySelectorAll(".chat-entry");
      // Include a short question above its answer whenever there is space.
      const startOfExchange = (index) => {
        const question = rows[index - 1];
        return question?.classList.contains("entry-user") && question.offsetHeight < feed.clientHeight / 2
          ? index - 1 : index;
      };
      const firstVisit = rendered === null;
      const sent = this.activeMessages.at(-1)?.id.startsWith("tmp_");
      const previous = rendered;
      rendered = count;

      if (!count || sent) {
        this.unreadAt = null;
        this.jumpToLatest();
        return;
      }

      if (firstVisit && saved && read < count) {
        // A long response may be only partly read. Restore its offset before
        // showing any newer messages that arrived while the chat was closed.
        const divider = read + (saved.offset > 0 ? 1 : 0);
        this.unreadAt = divider < count ? divider : null;
        await this.$nextTick();
        if (current !== revision) return;
        const anchor = saved.offset ? rows[read].querySelector(".message-body") : rows[startOfExchange(read)];
        feed.scrollTop = anchor.offsetTop - rows[0].offsetTop + saved.offset;
      } else if (firstVisit && (!saved || read > count)) {
        // No prior visit. Start at the latest exchange, including its question.
        const start = startOfExchange(count - 1);
        read = start;
        feed.scrollTop = rows[start].offsetTop - rows[0].offsetTop;
      } else if (firstVisit || count < previous) {
        this.jumpToLatest();
        return;
      } else if (count > previous) {
        if ((returning || !this.atBottom) && !this.newBelow) this.unreadAt = previous;
        if (this.atBottom) {
          // Reveal the start of a new long answer without skipping to its end.
          await this.$nextTick();
          if (current !== revision) return;
          feed.scrollTop = rows[startOfExchange(previous)].offsetTop - rows[0].offsetTop;
        } else {
          this.newBelow = true;
        }
      }
      this.rememberPosition();
    },

    rememberPosition() {
      const feed = this.$refs.feed;
      if (!visible || rendered === null || !feed.clientHeight || document.hidden) return;
      const bottom = feed.scrollTop + feed.clientHeight;
      this.atBottom = bottom >= feed.scrollHeight - 2;
      let offset = 0;
      if (this.atBottom) {
        this.newBelow = false;
        read = rendered;
      } else {
        const rows = feed.getElementsByClassName("chat-entry");
        while (read < rendered && rows[read].offsetTop + rows[read].offsetHeight <= bottom) read++;
        if (read < rendered) {
          // The unread divider above the body may be gone on the next visit.
          const body = rows[read].querySelector(".message-body");
          offset = Math.max(0, feed.scrollTop + rows[0].offsetTop - body.offsetTop);
        }
      }
      // Scrolling back through older messages cannot make a reply unread again.
      if (read === saved?.read && offset <= saved.offset) return;
      saved = { read, offset };
      localStorage.setItem(key, JSON.stringify(saved));
    },

    jumpToLatest() {
      this.$refs.feed.scrollTop = this.$refs.feed.scrollHeight;
      this.rememberPosition();
    },
  };
}

function perfectCrewApp() {
  let officeTrigger;
  let employeeRequest = 0;
  const savedScene = localStorage.getItem("perfectcrew.scene");
  const initialScene = SCENES.some((s) => s.id === savedScene) ? savedScene : "loft";
  const savedLayout = localStorage.getItem("perfectcrew.layout") === "roster" ? "roster" : "scene";

  return {
    view: "office", // office | hire | candidates | permissions | employee
    officeLayout: savedLayout, // scene | roster
    sceneId: initialScene,
    rosterQuery: "",
    rosterStatus: "",
    detailTab: "chat", // chat | blog

    busy: {}, // per-action in-flight flags (e.g. "audition", "turn:<id>", "mcp:<id>")
    error: "",
    notice: "",

    config: null,
    settingsDraft: { openrouterKey: "", openaiKey: "", about: "" },
    employees: [],

    brief: { job_description: "", current_struggle: "", success_definition: "" },
    candidates: [],

    activeEmployee: null,
    activeBlogEntries: [],
    activeMessages: [],
    historyRevision: null,
    checkins: {},
    adding: "", // "" | "mcp" | "browser" | "dir"
    draft: {},
    chatDrafts: {},
    imageDrafts: {},

    get chatImages() {
      return this.imageDrafts[this.activeEmployee?.id] || [];
    },

    get readingImages() {
      return this.isBusy(`images:${this.activeEmployee?.id}`);
    },

    async attachImages(files) {
      const empId = this.activeEmployee?.id;
      if (!empId || !files.length || this.isActiveBusy() || this.readingImages) return;
      const limits = this.config?.chat_images;
      if (!limits) {
        this.error = "Restart the Perfect Crew server to enable image attachments.";
        return;
      }
      const current = this.chatImages;
      const batch = Array.from(files);
      if (current.length + batch.length > limits.count) {
        this.error = `Attach up to ${limits.count} images per message.`;
        return;
      }
      if ([...current, ...batch].reduce((sum, file) => sum + file.size, 0) > limits.bytes) {
        this.error = `Images must total ${limits.bytes / 1024 / 1024} MB or less.`;
        return;
      }
      await this.runBusy(`images:${empId}`, async () => {
        const images = await Promise.all(batch.map(readChatImage));
        this.imageDrafts[empId] = [...current, ...images];
      });
    },

    get chatInput() {
      return this.chatDrafts[this.activeEmployee?.id] || "";
    },

    set chatInput(text) {
      if (this.activeEmployee) this.chatDrafts[this.activeEmployee.id] = text;
    },

    async init() {
      await Promise.all([this.loadConfig(), this.loadEmployees()]);
      setInterval(() => this.pollBackground(), 4000);
    },

    isBusy(key) {
      return Boolean(this.busy[key]);
    },

    isAnyBusy(prefix) {
      return Object.keys(this.busy).some((k) => k.startsWith(prefix));
    },

    isActiveBusy() {
      const emp = this.activeEmployee;
      return Boolean(emp && (emp.status === "working" || this.checkins[emp.id] || this.isBusy(`turn:${emp.id}`)));
    },

    isViewing(employeeId, view = "employee") {
      return this.view === view && this.activeEmployee?.id === employeeId;
    },

    async runBusy(key, fn) {
      if (this.busy[key]) return;
      this.error = "";
      this.busy = { ...this.busy, [key]: true };
      try {
        return await fn();
      } catch (err) {
        this.error = err.message;
      } finally {
        const next = { ...this.busy };
        delete next[key];
        this.busy = next;
      }
    },

    currentScene() {
      return SCENES.find((s) => s.id === this.sceneId) || SCENES[0];
    },

    stepScene(delta) {
      const idx = SCENES.findIndex((s) => s.id === this.sceneId);
      this.sceneId = SCENES[(idx + delta + SCENES.length) % SCENES.length].id;
      localStorage.setItem("perfectcrew.scene", this.sceneId);
    },

    setOfficeLayout(layout) {
      this.officeLayout = layout;
      localStorage.setItem("perfectcrew.layout", layout);
    },

    sceneCast() {
      const spots = this.currentScene().spots;
      return this.employees.map((person, idx) => {
        const [x, y] = spots[idx % spots.length];
        return {
          person,
          upper: y < 40,
          style: `left:${x}%;top:${y}%;z-index:${Math.round(y)}`,
        };
      });
    },

    filteredDirectory() {
      const q = this.rosterQuery.trim().toLowerCase();
      return this.employees.filter((emp) => {
        if (this.rosterStatus && emp.status !== this.rosterStatus) return false;
        if (!q) return true;
        return [emp.name, emp.role_title, emp.model_name]
          .some((val) => String(val || "").toLowerCase().includes(q));
      });
    },

    rosterSummary() {
      const shown = this.filteredDirectory().length;
      const total = this.employees.length;
      return shown === total
        ? `${total} agent${total === 1 ? "" : "s"}`
        : `${shown} of ${total} agents`;
    },

    avatarHtml(person, closeUp = false) {
      if (!person) return "";
      return window.renderAvatar(person.avatar_id || 0, person.status || "active", closeUp);
    },

    avatarLabels() {
      return window.AVATAR_LABELS || [];
    },

    openAvatarPicker() {
      if (!this.activeEmployee) return;
      this.$refs.picker?.showModal();
    },

    async saveAvatar(avatarId) {
      if (!this.activeEmployee) return;
      const view = this.view;
      await this.runBusy("avatar", async () => {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/avatar`, {
          method: "PATCH",
          body: JSON.stringify({ avatar_id: avatarId }),
        });
        if (this.isViewing(data.employee.id, view)) {
          this.activeEmployee.avatar_id = data.employee.avatar_id;
          this.$refs.picker?.close();
        }
        await this.loadEmployees();
      });
    },

    modelAndCost(person) {
      if (!person) return "";
      const cost = Number(person.total_cost_usd || 0);
      return cost > 0
        ? `${person.model_name} · $${cost.toFixed(4)}`
        : String(person.model_name || "");
    },

    statusLabel(status) {
      if (status === "working") return "Working…";
      if (status === "attention") return "Needs attention";
      if (status === "onboarding") return "Needs setup";
      if (status === "error") return "Error";
      return "Active";
    },

    hasAnyApiKey() {
      const configured = this.config?.configured || {};
      return Boolean(configured.openrouter || configured.openai);
    },

    hasAbout() {
      return Boolean(this.config?.configured?.about);
    },

    async api(url, options = {}) {
      const resp = await fetch(url, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Request failed (${resp.status})`);
      }
      return data;
    },

    async loadConfig() {
      try {
        this.config = await this.api("/api/config");
      } catch (err) {
        this.error = err.message;
      }
    },

    async loadEmployees() {
      try {
        const data = await this.api("/api/employees");
        this.employees = data.employees || [];
      } catch (err) {
        this.error = err.message;
      }
    },

    async pollBackground() {
      if (this.view === "office" || this.employees.some((e) => e.status === "working")) {
        await this.loadEmployees();
      }
      const polled = this.activeEmployee;
      if (!polled || this.view !== "employee") return;
      const current = () => this.view === "employee" && this.activeEmployee === polled &&
        !this.isBusy(`turn:${polled.id}`);
      if (!current()) return;
      const query = this.historyRevision ? `?history_revision=${encodeURIComponent(this.historyRevision)}` : "";
      try {
        const data = await this.api(`/api/employees/${polled.id}${query}`);
        if (current()) this.applyEmployeeDetail(data);
      } catch (_) {
        const run = this.checkins[polled.id];
        if (run && current()) run.label = "Reconnecting…";
      }
    },

    handleEscape(event) {
      // Native dialogs (including removal confirmation) handle Escape themselves.
      if (event.defaultPrevented || event.isComposing || event.repeat ||
          event.metaKey || event.ctrlKey || event.altKey || event.shiftKey ||
          document.querySelector("dialog[open]")) return;

      const focused = document.activeElement;
      const details = focused.closest("details[open]");
      if (this.error || this.notice) {
        this.error = this.notice = "";
      } else if (this.view === "permissions" && this.adding) {
        this.toggleAdd(this.adding);
      } else if (focused.matches('input[type="search"]') && this.rosterQuery) {
        this.rosterQuery = "";
      } else if (focused.matches("textarea, input, select, [contenteditable]")) {
        focused.blur();
      } else if (details) {
        details.open = false;
        details.querySelector("summary").focus();
      } else if (this.view === "office") {
        if (this.officeLayout !== "roster" || !(this.rosterQuery || this.rosterStatus)) return;
        this.rosterQuery = this.rosterStatus = "";
      } else {
        // Use the innermost visible Back action, including its disabled state.
        const actions = document.querySelectorAll("[data-escape-back]");
        const back = Array.from(actions).filter(el => el.getClientRects().length).at(-1);
        if (!back || back.disabled) return;
        back.click();
        if (this.view === "office") {
          // WebKit needs the crew view to have a layout before it can receive focus.
          this.$nextTick(() => requestAnimationFrame(() => officeTrigger?.focus({ preventScroll: true })));
        }
      }
      event.preventDefault();
    },

    goOffice() {
      this.error = "";
      this.notice = "";
      this.adding = "";
      this.view = "office";
      this.loadEmployees();
    },

    goHire(trigger) {
      officeTrigger = trigger;
      this.error = "";
      this.notice = "";
      this.candidates = [];
      this.view = "hire";
    },

    async submitAudition() {
      this.error = "";
      if (!this.hasAnyApiKey() || !this.hasAbout()) {
        this.openSettings();
        this.error = !this.hasAnyApiKey()
          ? "Please add an OpenRouter or OpenAI API key in Settings first."
          : "Please add a short 'About your organisation' description in Settings first.";
        return;
      }
      if (
        !this.brief.job_description.trim() ||
        !this.brief.current_struggle.trim() ||
        !this.brief.success_definition.trim()
      ) {
        this.error = "Please answer all 3 questions so candidates can pitch properly.";
        return;
      }
      await this.runBusy("audition", async () => {
        const data = await this.api("/api/hire/audition", {
          method: "POST",
          body: JSON.stringify(this.brief),
        });
        this.candidates = data.candidates || [];
        this.view = "candidates";
      });
    },

    async hireCandidate(candidate) {
      await this.runBusy(`hire:${candidate.id}`, async () => {
        const data = await this.api("/api/hire/select", {
          method: "POST",
          body: JSON.stringify({ employee_id: candidate.id }),
        });
        this.activeEmployee = data.employee;
        this.adding = "";
        this.view = "permissions";
        await this.loadEmployees();
      });
    },

    async openEmployee(emp, trigger) {
      const request = ++employeeRequest;
      const from = this.view;
      const current = () => request === employeeRequest && this.view === from;
      if (trigger) officeTrigger = trigger;
      this.error = "";
      this.notice = "";
      this.adding = "";
      try {
        const data = await this.api(`/api/employees/${emp.id}`);
        if (!current()) return;
        this.applyEmployeeDetail(data);
        if (this.activeEmployee.status === "onboarding") {
          this.view = "permissions";
        } else {
          this.detailTab = "chat";
          this.view = "employee";
        }
      } catch (err) {
        if (current()) this.error = err.message;
      }
    },

    async openActiveWorkspace() {
      if (!this.activeEmployee) return;
      this.error = "";
      try {
        await this.api(`/api/employees/${this.activeEmployee.id}/open-workspace`, {
          method: "POST",
        });
      } catch (err) {
        this.error = err.message;
      }
    },

    async copyActiveSshKey() {
      if (!this.activeEmployee) return;
      const { id, name } = this.activeEmployee;
      this.error = "";
      this.notice = "";
      try {
        const data = await this.api(`/api/employees/${id}/ssh-key`, {
          method: "POST",
        });
        if (!this.isViewing(id)) return;
        await copyTextToClipboard(data.public_key);
        this.notice = `Copied ${name}'s SSH public key to clipboard.`;
      } catch (err) {
        this.error = err.message;
      }
    },

    openPermissionsForActive() {
      this.error = "";
      this.notice = "";
      this.adding = "";
      this.view = "permissions";
    },

    toggleAdd(kind) {
      if (this.adding === kind) {
        this.adding = "";
        this.draft = {};
      } else {
        this.adding = kind;
        this.draft = { ...ADD_DEFAULTS[kind] };
      }
    },

    async chooseFolderFor(dirItem) {
      const picked = await pickNativeFolder();
      if (picked) {
        dirItem.path = picked;
        dirItem.granted = true;
        await this.savePermissions(true);
      } else {
        this.notice = "Paste a folder path directly (native folder picker activates inside the Mac app).";
      }
    },

    addCustomDir() {
      if (!this.draft.label?.trim() || !this.draft.path?.trim()) return;
      this.activeEmployee.permissions.directories.push({
        id: "dir_" + Math.random().toString(36).slice(2, 7),
        label: this.draft.label.trim(),
        why_needed: "Added manually",
        access_mode: this.draft.access_mode || "read",
        path: this.draft.path.trim(),
        granted: true,
      });
      this.adding = "";
      this.draft = {};
      this.savePermissions(true);
    },

    addCustomMcp() {
      if (!this.draft.name?.trim()) return;
      const id =
        this.draft.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") ||
        ("mcp_" + Math.random().toString(36).slice(2, 6));
      this.activeEmployee.permissions.mcp_servers.push({
        id,
        name: this.draft.name.trim(),
        why_needed: "Added manually",
        url: (this.draft.url || "").trim(),
        oauth: Boolean(this.draft.oauth),
        enabled: false,
        connected: false,
        discovered_tools: [],
        last_error: "",
      });
      this.adding = "";
      this.draft = {};
      this.savePermissions(true);
    },

    addCustomBrowserLogin() {
      if (!this.draft.name?.trim() || !this.draft.url?.trim()) return;
      const id =
        this.draft.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") ||
        ("site_" + Math.random().toString(36).slice(2, 6));
      if (!this.activeEmployee.permissions.browser_logins) {
        this.activeEmployee.permissions.browser_logins = [];
      }
      this.activeEmployee.permissions.browser_logins.push({
        id,
        name: this.draft.name.trim(),
        url: this.draft.url.trim(),
        why_needed: "Added manually",
        granted: false,
      });
      this.adding = "";
      this.draft = {};
      this.savePermissions(true);
    },

    async removePermission(group, id) {
      if (!this.activeEmployee?.permissions?.[group]) return;
      this.activeEmployee.permissions[group] =
        this.activeEmployee.permissions[group].filter((item) => item.id !== id);
      await this.savePermissions(true);
    },

    async openBrowser(login = null) {
      if (!this.activeEmployee) return;
      const { id } = this.activeEmployee;
      const view = this.view;
      this.notice = "";
      const key = `browser:${login ? login.id : "sidebar"}`;
      await this.runBusy(key, async () => {
        if (login && !(await this.savePermissions(true))) return;
        const body = login ? { login_id: login.id, url: login.url } : {};
        const data = await this.api(
          `/api/employees/${id}/browser/open`,
          { method: "POST", body: JSON.stringify(body) }
        );
        if (!this.isViewing(id, view)) return;
        this.activeEmployee = data.employee;
        this.notice = login
          ? `Opened ${this.activeEmployee.name}'s Chrome profile at ${login.url}. Sign in there and leave Chrome open.`
          : `Opened ${this.activeEmployee.name}'s Chrome profile (${data.cdp_url}).`;
      });
    },

    async savePermissions(silent = false) {
      if (!this.activeEmployee) return false;
      try {
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/permissions`,
          {
            method: "PUT",
            body: JSON.stringify(this.activeEmployee.permissions),
          }
        );
        if (!this.isViewing(data.employee.id, "permissions")) return false;
        this.activeEmployee = data.employee;
        if (!silent) this.notice = "Permissions saved.";
        return true;
      } catch (err) {
        this.error = err.message;
        return false;
      }
    },

    async connectMcp(server) {
      const { id } = this.activeEmployee;
      this.notice = "";
      await this.runBusy(`mcp:${server.id}`, async () => {
        try {
          const data = await this.api(
            `/api/employees/${id}/mcp/${server.id}/connect`,
            { method: "POST", body: JSON.stringify({ server }) }
          );
          if (!this.isViewing(id, "permissions")) return;
          this.activeEmployee = data.employee;
          this.notice = `Connected to ${server.name} (${data.tools.length} tools discovered).`;
        } catch (err) {
          try {
            const latest = await this.api(`/api/employees/${id}`);
            if (this.isViewing(id, "permissions")) this.activeEmployee = latest.employee;
          } catch (_) {}
          throw err;
        }
      });
    },

    async startDay1() {
      this.error = "";
      if (!(await this.savePermissions(true))) return;
      await this.runBusy("day1", async () => {
        await this.api(`/api/employees/${this.activeEmployee.id}/day1`, {
          method: "POST",
        });
        this.view = "office";
        await this.loadEmployees();
        this.notice = `${this.activeEmployee.name} has started Day 1! Click their avatar anytime to watch progress.`;
      });
    },

    applyEmployeeDetail(data) {
      this.activeEmployee = data.employee;
      this.updateCheckin(data.employee);
      this.activeBlogEntries = data.blog_entries || [];
      if (data.history) {
        this.historyRevision = data.history_revision;
        this.activeMessages = historyToMessages(data.history, data.employee.id);
      }
    },

    async runCheckin() {
      const empId = this.activeEmployee?.id;
      if (!empId || this.isActiveBusy()) return;
      this.notice = "";
      this.checkins[empId] = { label: "Starting…" };
      const employee = await this.runBusy(`turn:${empId}`, async () => {
        const data = await this.api(`/api/employees/${empId}/checkin`, { method: "POST" });
        if (!data.started || data.employee?.id !== empId) {
          throw new Error("The server didn't confirm the check-in.");
        }
        return data.employee;
      });
      if (!employee) {
        delete this.checkins[empId];
        return;
      }
      this.checkins[empId] = { label: "Running…", lastRun: employee.last_run_at };
      if (this.isViewing(empId)) this.activeEmployee = employee;
    },

    updateCheckin(emp) {
      const run = this.checkins[emp.id];
      if (!run || this.isBusy(`turn:${emp.id}`)) return;
      if (emp.status === "working") {
        run.label = "Running…";
        return;
      }
      delete this.checkins[emp.id];
      // The POST only acknowledges the job. A successful turn advances last_run_at.
      if (emp.last_error) {
        this.error = `${emp.name}'s check-in hit an error. ${emp.last_error}`;
      } else if (!emp.last_run_at || emp.last_run_at === run.lastRun) {
        this.error = `${emp.name}'s check-in stopped without recording a run. Please try again.`;
      } else {
        this.notice = `${emp.name} finished the check-in.`;
      }
    },

    async sendChat() {
      const text = this.chatInput.trim();
      const empId = this.activeEmployee?.id;
      const attachments = this.chatImages;
      if ((!text && !attachments.length) || !empId || this.isActiveBusy() || this.readingImages) return;
      const images = attachments.map(image => image.url);
      this.chatInput = "";
      delete this.imageDrafts[empId];
      this.activeMessages.push({
        id: "tmp_" + Date.now(),
        role: "user",
        content: text,
        images,
        prompt: images.length ? null : describePrompt(text),
        activity: [],
        timestamp: new Date().toISOString(),
      });
      await this.runBusy(`turn:${empId}`, async () => {
        let data;
        try {
          data = await this.api(`/api/employees/${empId}/chat`, {
            method: "POST",
            body: JSON.stringify({ message: text, images }),
          });
        } catch (err) {
          this.chatDrafts[empId] = text;
          this.imageDrafts[empId] = attachments;
          if (this.activeEmployee?.id === empId && this.activeMessages.at(-1)?.id.startsWith("tmp_")) {
            this.activeMessages.pop();
          }
          throw err;
        }
        if (this.isViewing(empId)) this.applyEmployeeDetail(data);
        await this.loadEmployees();
      });
    },

    async dismissAttention() {
      if (!this.activeEmployee) return;
      this.error = "";
      try {
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/attention`,
          { method: "DELETE" }
        );
        if (this.isViewing(data.employee.id)) this.activeEmployee = data.employee;
        await this.loadEmployees();
      } catch (err) {
        this.error = err.message;
      }
    },

    async removeActiveEmployee() {
      if (!this.activeEmployee || this.isActiveBusy() || this.readingImages) return;
      const { id } = this.activeEmployee;
      try {
        await this.api(`/api/employees/${id}`, { method: "DELETE" });
        localStorage.removeItem("perfectcrew.chat." + id);
        delete this.chatDrafts[id];
        delete this.imageDrafts[id];
        delete this.checkins[id];
        if (this.activeEmployee?.id === id) {
          this.activeEmployee = null;
          this.activeMessages = [];
          this.activeBlogEntries = [];
          this.goOffice();
        } else {
          await this.loadEmployees();
        }
      } catch (err) {
        this.error = err.message;
      }
    },

    closeOnBackdrop(event) {
      const dialog = event.currentTarget;
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const inside =
        event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom;
      if (!inside) dialog.close();
    },

    openSettings() {
      this.error = "";
      const cfg = this.config || {};
      this.settingsDraft = {
        openrouterKey: "",
        openaiKey: "",
        about: cfg.about || "",
      };
      this.$refs.settings?.showModal();
    },

    async saveSettings() {
      await this.runBusy("settings", async () => {
        this.config = await this.api("/api/config", {
          method: "PUT",
          body: JSON.stringify({
            openrouter_api_key: this.settingsDraft.openrouterKey,
            openai_api_key: this.settingsDraft.openaiKey,
            about: this.settingsDraft.about,
          }),
        });
        this.$refs.settings?.close();
        this.notice = "Settings saved.";
      });
    },

    formatTime(iso) {
      if (!iso) return "";
      try {
        return new Date(iso).toLocaleString([], {
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        });
      } catch {
        return "";
      }
    },

    statusPillClass(status) {
      if (status === "working") return "pill pill-working";
      if (status === "attention") return "pill pill-attention";
      if (status === "onboarding") return "pill pill-onboarding";
      if (status === "error") return "pill pill-error";
      return "pill pill-active";
    },
  };
}
