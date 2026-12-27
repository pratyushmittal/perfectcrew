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

function describeAutomatedPrompt(text, isCompaction = false) {
  if (isCompaction) {
    const summaryMatch = text.match(/<summary>\n([\s\S]*?)\n<\/summary>/);
    const firstLine = (summaryMatch?.[1] || "")
      .split("\n")
      .map((l) => l.replace(/^#+\s*/, "").trim())
      .find(Boolean);
    return {
      label: "Session hand-off",
      preview: firstLine || "Continuing from compacted chat history.",
    };
  }
  const match = text.match(/^\[([^\]—]+?)(?: — [^\]]+)?\]\s*/);
  if (match) {
    const preview = text
      .slice(match[0].length)
      .replace(/^You asked to be nudged now for:\s*/, "");
    return { label: match[1].trim(), preview };
  }
  return { label: "Automated prompt", preview: text.split("\n")[0] || text };
}

function historyToMessages(history, employeeId) {
  const messages = [];
  let activity = [];
  let inScheduleCheck = false;

  for (let i = 0; i < (history || []).length; i++) {
    const item = history[i];
    if (!item || typeof item !== "object") continue;
    const role = item.role;
    const type = item.type;
    const id = `m-${i}`;
    const timestamp = item.timestamp || "";

    if (type === "function_call") {
      const name = item.name || "tool";
      const args = item.arguments || "{}";
      let summary = name;
      try {
        const parsed = JSON.parse(args);
        if (typeof parsed?.intent === "string" && parsed.intent.trim()) {
          summary = `${name} — ${parsed.intent.trim()}`;
        }
      } catch (_) {}
      activity.push({ id, summary, content: args });
      continue;
    }

    if (role !== "user" && role !== "assistant" && role !== "system" && type !== "message") {
      continue;
    }

    const text = extractHistoryText(item.content);
    const images =
      role === "user" && Array.isArray(item.content) && employeeId
        ? item.content
            .filter(
              (p) =>
                p?.type === "input_image" &&
                typeof p.image_url === "string" &&
                p.image_url.startsWith("chat-images/")
            )
            .map((p) => `/api/employees/${employeeId}/files/${p.image_url}`)
        : [];
    if (!text && !images.length) continue;

    const isAssistant = role !== "user" && role !== "system";
    const isAutomatedUser = role === "user" && Boolean(item.is_automated);
    const content = isAssistant ? formatAssistantHistoryText(text) : text;

    if (!isAssistant) {
      if (isAutomatedUser && HIDDEN_USER_PREFIXES.some((p) => text.startsWith(p))) continue;
      inScheduleCheck =
        isAutomatedUser && messages.length > 0 && text.startsWith("[Automated Schedule Check");
    }

    // Fold intermediate progress commentary and schedule bookkeeping into Activity.
    if (item.phase === "commentary") {
      activity.push({ id, summary: "Progress update", content });
      continue;
    }
    if (inScheduleCheck) {
      activity.push({
        id,
        summary: isAssistant ? "Next check-in" : "Schedule request",
        content,
      });
      if (isAssistant) inScheduleCheck = false;
      continue;
    }

    if (!isAssistant && messages.length && activity.length) {
      messages.at(-1).activity.push(...activity);
      activity = [];
    }

    const prev = messages.at(-1);
    if (isAutomatedUser && content.startsWith("[Automated Resume]") && prev?.role === "user") {
      prev.resumed = true;
      activity.push({ id, summary: "Resumed task", content });
      continue;
    }

    messages.push({
      id,
      role: isAssistant ? "assistant" : role,
      content,
      timestamp,
      images,
      prompt: isAutomatedUser
        ? describeAutomatedPrompt(content, item.is_compaction === true)
        : null,
      activity,
    });
    activity = [];
  }

  if (activity.length) {
    if (messages.length) {
      messages.at(-1).activity.push(...activity);
    } else {
      messages.push({
        id: "activity",
        role: "system",
        content: "Work in progress",
        timestamp: "",
        images: [],
        prompt: null,
        activity,
      });
    }
  }
  return messages;
}

async function readImageFile(file) {
  if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
    throw new Error("Choose a PNG, JPEG, WebP, or GIF image.");
  }
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.readAsDataURL(file);
  });
  const img = new Image();
  img.src = url;
  await img.decode().catch(() => {
    throw new Error(`Could not open ${file.name} as an image.`);
  });
  return { url, name: file.name || "image", size: file.size };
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
  return (
    window.markdown.parse(src, {
      disableHeadlineAnchors: true,
      allowJSURIs: false,
      parseFlags:
        ParseFlags.COLLAPSE_WHITESPACE |
        ParseFlags.PERMISSIVE_URL_AUTO_LINKS |
        ParseFlags.NO_HTML |
        ParseFlags.TABLES |
        ParseFlags.STRIKETHROUGH |
        ParseFlags.TASK_LISTS,
    }) || ""
  ).replace(/&lt;br\s*\/?&gt;/gi, "<br>");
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

function formatBlockquote(text) {
  return String(text || "")
    .trim()
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => (line.trim() ? `> ${line}` : ">"))
    .join("\n");
}

function selectionElement(node) {
  return node?.nodeType === 1 ? node : node?.parentElement || null;
}

function loadSavedSceneSpots() {
  try {
    const raw = JSON.parse(localStorage.getItem("perfectcrew.sceneSpots") || "{}");
    return raw && typeof raw === "object" ? raw : {};
  } catch {
    return {};
  }
}

function perfectCrewApp() {
  let openEmployeeSeq = 0;
  let selecting = false;
  let dragState = null;
  let skipActorClickUntil = 0;
  const savedScene = localStorage.getItem("perfectcrew.scene");
  const initialScene = SCENES.some((s) => s.id === savedScene) ? savedScene : "loft";
  const savedLayout = localStorage.getItem("perfectcrew.layout") === "roster" ? "roster" : "scene";

  return {
    view: "office", // office | hire | candidates | permissions | employee
    officeLayout: savedLayout, // scene | roster
    sceneId: initialScene,
    sceneSpots: loadSavedSceneSpots(),
    draggingActorId: null,
    rosterQuery: "",
    rosterStatus: "",
    detailTab: "chat", // chat | blog

    busy: {}, // per-action in-flight flags (e.g. "audition", "chat:<id>", "checkin:<id>", "images:<id>")
    error: "",
    notice: "",

    config: null,
    settingsDraft: { openrouterKey: "", openaiKey: "", geminiKey: "", about: "" },
    employees: [],

    brief: { job_description: "", current_struggle: "", success_definition: "" },
    candidates: [],

    activeEmployee: null,
    activeBlogEntries: [],
    activeMessages: [],
    historyUpdateTime: null,
    adding: "", // "" | "mcp" | "browser" | "dir"
    draft: {},
    chatDrafts: {}, // { [empId]: { text: "", images: [] } }
    draggingImages: false,
    unreadIndex: null,
    chatAtBottom: true,
    hasNewBelow: false,
    quoteBtn: null,

    async init() {
      await Promise.all([this.loadConfig(), this.loadEmployees()]);
      setInterval(() => this.pollBackground(), 4000);
      document.addEventListener("mousedown", (event) => {
        if (event.target?.closest?.(".quote-popover")) return;
        selecting = true;
        this.quoteBtn = null;
      });
      document.addEventListener("mouseup", () => {
        if (!selecting) return;
        selecting = false;
        this.updateQuotePopover();
      });
      document.addEventListener("selectionchange", () => {
        if (!selecting) this.updateQuotePopover();
      });
    },

    isBusy(key) {
      return Boolean(this.busy[key]);
    },

    isAnyBusy(prefix) {
      return Object.keys(this.busy).some((k) => k.startsWith(prefix));
    },

    isActiveBusy() {
      const emp = this.activeEmployee;
      return Boolean(
        emp &&
          (emp.status === "working" ||
            this.isBusy(`chat:${emp.id}`) ||
            this.isBusy(`checkin:${emp.id}`) ||
            this.isBusy(`compact:${emp.id}`))
      );
    },

    activeChatDraft() {
      const id = this.activeEmployee?.id;
      if (!id) return { text: "", images: [] };
      if (!this.chatDrafts[id]) this.chatDrafts[id] = { text: "", images: [] };
      return this.chatDrafts[id];
    },

    canSendChat() {
      const empId = this.activeEmployee?.id;
      if (!empId || this.isActiveBusy() || this.isBusy(`images:${empId}`)) return false;
      const d = this.activeChatDraft();
      return Boolean(d.text.trim() || d.images.length);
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
      const scene = this.currentScene();
      const custom = this.sceneSpots[scene.id] || {};
      return this.employees.map((person, idx) => {
        const saved = custom[person.id];
        const [x, y] =
          Array.isArray(saved) && saved.length === 2
            ? saved
            : scene.spots[idx % scene.spots.length];
        return {
          person,
          x,
          y,
          upper: y < 40,
          style: `left:${x}%;top:${y}%;z-index:${Math.round(y)}`,
        };
      });
    },

    startActorDrag(item, event) {
      if (event.button !== 0) return;
      const stage = this.$refs.stage;
      if (!stage) return;
      const state = {
        empId: item.person.id,
        sceneId: this.sceneId,
        startX: event.clientX,
        startY: event.clientY,
        origX: item.x,
        origY: item.y,
        stageRect: stage.getBoundingClientRect(),
        moved: false,
      };
      dragState = state;

      const onMove = (e) => {
        if (dragState !== state) return;
        const dx = e.clientX - state.startX;
        const dy = e.clientY - state.startY;
        if (!state.moved) {
          if (Math.hypot(dx, dy) < 6) return;
          state.moved = true;
          this.draggingActorId = state.empId;
        }
        const { width, height } = state.stageRect;
        if (!width || !height) return;
        const nx = Math.round(Math.min(94, Math.max(6, state.origX + (dx / width) * 100)) * 10) / 10;
        const ny = Math.round(Math.min(90, Math.max(20, state.origY + (dy / height) * 100)) * 10) / 10;
        this.sceneSpots = {
          ...this.sceneSpots,
          [state.sceneId]: { ...(this.sceneSpots[state.sceneId] || {}), [state.empId]: [nx, ny] },
        };
      };

      const onEnd = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onEnd);
        window.removeEventListener("pointercancel", onEnd);
        if (dragState !== state) return;
        if (state.moved) {
          localStorage.setItem("perfectcrew.sceneSpots", JSON.stringify(this.sceneSpots));
          skipActorClickUntil = Date.now() + 250;
        }
        dragState = null;
        this.draggingActorId = null;
      };

      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onEnd);
      window.addEventListener("pointercancel", onEnd);
    },

    onActorClick(person) {
      if (Date.now() < skipActorClickUntil) return;
      this.openEmployee(person);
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
      await this.runBusy("avatar", async () => {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/avatar`, {
          method: "PATCH",
          body: JSON.stringify({ avatar_id: avatarId }),
        });
        this.activeEmployee = data.employee;
        this.$refs.picker?.close();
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
      return Boolean(configured.openrouter || configured.openai || configured.gemini);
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
      const polledId = this.activeEmployee?.id;
      if (this.view === "employee" && polledId && !this.isBusy(`chat:${polledId}`)) {
        try {
          const query =
            this.historyUpdateTime !== null
              ? `?history_update_time=${this.historyUpdateTime}`
              : "";
          const data = await this.api(`/api/employees/${polledId}${query}`);
          if (
            this.view === "employee" &&
            this.activeEmployee?.id === polledId &&
            !this.isBusy(`chat:${polledId}`)
          ) {
            const prevCount = this.activeMessages.length;
            this.activeEmployee = data.employee;
            this.activeBlogEntries = data.blog_entries || [];
            if (Array.isArray(data.history)) {
              this.historyUpdateTime = data.history_update_time ?? null;
              this.activeMessages = historyToMessages(data.history, polledId);
              if (this.detailTab === "chat" && this.activeMessages.length !== prevCount) {
                this.syncChatPosition({ prevCount });
              }
            }
          }
        } catch (_) {}
      }
    },

    goOffice() {
      if (this.view === "employee" && this.detailTab === "chat") {
        this.onChatScroll();
      }
      this.error = "";
      this.notice = "";
      this.adding = "";
      this.quoteBtn = null;
      this.view = "office";
      this.loadEmployees();
    },

    goHire() {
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

    async openEmployee(emp) {
      const seq = ++openEmployeeSeq;
      this.error = "";
      this.notice = "";
      this.adding = "";
      this.draggingImages = false;
      try {
        const data = await this.api(`/api/employees/${emp.id}`);
        if (seq !== openEmployeeSeq) return;
        this.activeEmployee = data.employee;
        this.activeBlogEntries = data.blog_entries || [];
        this.historyUpdateTime = data.history_update_time ?? null;
        this.activeMessages = historyToMessages(data.history || [], data.employee.id);
        this.unreadIndex = null;
        this.chatAtBottom = true;
        this.hasNewBelow = false;
        if (this.activeEmployee.status === "onboarding") {
          this.view = "permissions";
        } else {
          this.detailTab = "chat";
          this.view = "employee";
          this.syncChatPosition({ opening: true });
        }
      } catch (err) {
        if (seq === openEmployeeSeq) this.error = err.message;
      }
    },

    switchDetailTab(tab) {
      if (this.detailTab === tab) return;
      this.detailTab = tab;
      if (tab === "chat") {
        this.syncChatPosition({ opening: true });
      }
    },

    handleEscape(event) {
      if (event.defaultPrevented) return;
      if (document.querySelector("dialog[open]")) return;

      if (this.quoteBtn) {
        event.preventDefault();
        this.quoteBtn = null;
        window.getSelection()?.removeAllRanges();
        return;
      }

      const active = document.activeElement;
      if (active && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) {
        event.preventDefault();
        active.blur();
        return;
      }

      const openDetails = active?.closest?.("details[open]");
      if (openDetails) {
        event.preventDefault();
        openDetails.open = false;
        openDetails.querySelector("summary")?.focus();
        return;
      }

      if (this.view === "employee") {
        event.preventDefault();
        this.goOffice();
      } else if (this.view === "permissions" && !this.isBusy("day1")) {
        event.preventDefault();
        if (this.activeEmployee?.status === "onboarding") {
          this.goOffice();
        } else if (this.activeEmployee) {
          this.openEmployee(this.activeEmployee);
        }
      } else if (this.view === "candidates" && !this.isAnyBusy("hire:")) {
        event.preventDefault();
        this.view = "hire";
      } else if (this.view === "hire" && !this.isBusy("audition")) {
        event.preventDefault();
        this.goOffice();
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
      this.error = "";
      this.notice = "";
      try {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/ssh-key`, {
          method: "POST",
        });
        await copyTextToClipboard(data.public_key);
        this.notice = `Copied ${this.activeEmployee.name}'s SSH public key to clipboard.`;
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
      this.notice = "";
      const key = `browser:${login ? login.id : "sidebar"}`;
      await this.runBusy(key, async () => {
        if (login) await this.savePermissions(true);
        const body = login ? { login_id: login.id, url: login.url } : {};
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/browser/open`,
          { method: "POST", body: JSON.stringify(body) }
        );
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
        this.activeEmployee = data.employee;
        if (!silent) this.notice = "Permissions saved.";
        return true;
      } catch (err) {
        this.error = err.message;
        return false;
      }
    },

    async connectMcp(server) {
      this.notice = "";
      await this.runBusy(`mcp:${server.id}`, async () => {
        try {
          const data = await this.api(
            `/api/employees/${this.activeEmployee.id}/mcp/${server.id}/connect`,
            { method: "POST", body: JSON.stringify({ server }) }
          );
          this.activeEmployee = data.employee;
          this.notice = `Connected to ${server.name} (${data.tools.length} tools discovered).`;
        } catch (err) {
          try {
            const latest = await this.api(`/api/employees/${this.activeEmployee.id}`);
            this.activeEmployee = latest.employee;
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

    async attachImages(fileList) {
      const empId = this.activeEmployee?.id;
      const files = Array.from(fileList || []);
      if (!empId || !files.length || this.isActiveBusy() || this.isBusy(`images:${empId}`)) return;

      const limits = this.config?.chat_images || { count: 4, bytes: 10 * 1024 * 1024 };
      const draft = this.activeChatDraft();
      if (draft.images.length + files.length > limits.count) {
        this.error = `Attach up to ${limits.count} images per message.`;
        return;
      }
      const totalBytes = [...draft.images, ...files].reduce((sum, f) => sum + (f.size || 0), 0);
      if (totalBytes > limits.bytes) {
        this.error = `Images must total ${Math.round(limits.bytes / 1024 / 1024)} MB or less.`;
        return;
      }
      await this.runBusy(`images:${empId}`, async () => {
        const loaded = await Promise.all(files.map(readImageFile));
        draft.images.push(...loaded);
      });
    },

    openImageViewer(src) {
      if (!this.$refs.imageViewer || !this.$refs.fullImage) return;
      this.$refs.fullImage.src = src;
      this.$refs.imageViewer.showModal();
    },

    async sendChat() {
      if (!this.canSendChat()) return;
      const empId = this.activeEmployee.id;
      const prevDraft = this.activeChatDraft();
      const text = prevDraft.text.trim();
      const imageUrls = prevDraft.images.map((img) => img.url);
      this.chatDrafts[empId] = { text: "", images: [] };
      this.unreadIndex = null;
      this.activeMessages.push({
        id: "pending_" + Date.now(),
        pending: true,
        role: "user",
        content: text,
        images: imageUrls,
        prompt: null,
        activity: [],
        timestamp: new Date().toISOString(),
      });
      this.syncChatPosition();

      await this.runBusy(`chat:${empId}`, async () => {
        let data;
        try {
          data = await this.api(`/api/employees/${empId}/chat`, {
            method: "POST",
            body: JSON.stringify({ message: text, images: imageUrls }),
          });
        } catch (err) {
          this.chatDrafts[empId] = prevDraft;
          if (this.activeEmployee?.id === empId && this.activeMessages.at(-1)?.pending) {
            this.activeMessages.pop();
          }
          throw err;
        }
        if (this.activeEmployee?.id === empId) {
          this.activeEmployee = data.employee;
          this.activeBlogEntries = data.blog_entries || this.activeBlogEntries;
          if (Array.isArray(data.history)) {
            this.historyUpdateTime = data.history_update_time ?? null;
            this.activeMessages = historyToMessages(data.history, empId);
          }
          this.unreadIndex = null;
          this.syncChatPosition();
        }
        await this.loadEmployees();
      });
    },

    async triggerManualCheckin() {
      const empId = this.activeEmployee?.id;
      if (!empId || this.isActiveBusy()) return;
      this.notice = "";
      await this.runBusy(`checkin:${empId}`, async () => {
        const data = await this.api(`/api/employees/${empId}/checkin`, {
          method: "POST",
        });
        if (this.activeEmployee?.id === empId) {
          this.activeEmployee = data.employee;
        }
        this.notice = `${data.employee.name} is running a fresh check-in…`;
        await this.loadEmployees();
      });
    },

    async compactActiveChat() {
      const empId = this.activeEmployee?.id;
      if (!empId || this.isActiveBusy() || !this.activeMessages.length) return;
      this.notice = "";
      await this.runBusy(`compact:${empId}`, async () => {
        const data = await this.api(`/api/employees/${empId}/compact`, {
          method: "POST",
        });
        if (this.activeEmployee?.id === empId) {
          this.activeEmployee = data.employee;
        }
        this.notice = `${data.employee.name} is compacting chat history…`;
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
        if (this.activeEmployee?.id === data.employee.id) {
          this.activeEmployee = data.employee;
        }
        await this.loadEmployees();
      } catch (err) {
        this.error = err.message;
      }
    },

    async removeActiveEmployee() {
      if (!this.activeEmployee || this.isActiveBusy()) return;
      const id = this.activeEmployee.id;
      try {
        await this.api(`/api/employees/${id}`, { method: "DELETE" });
        localStorage.removeItem("perfectcrew.chatRead." + id);
        delete this.chatDrafts[id];
        let spotsChanged = false;
        for (const sceneMap of Object.values(this.sceneSpots)) {
          if (sceneMap && id in sceneMap) {
            delete sceneMap[id];
            spotsChanged = true;
          }
        }
        if (spotsChanged) {
          localStorage.setItem("perfectcrew.sceneSpots", JSON.stringify(this.sceneSpots));
        }
        this.activeEmployee = null;
        this.activeMessages = [];
        this.activeBlogEntries = [];
        this.goOffice();
      } catch (err) {
        this.error = err.message;
      }
    },

    getSavedReadCount(empId) {
      const raw = localStorage.getItem("perfectcrew.chatRead." + empId);
      const parsed = raw === null ? null : Number(raw);
      return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
    },

    saveReadCount(empId, count) {
      if (!empId || !Number.isSafeInteger(count) || count < 0) return;
      localStorage.setItem("perfectcrew.chatRead." + empId, String(count));
    },

    async syncChatPosition({ opening = false, prevCount = 0 } = {}) {
      const empId = this.activeEmployee?.id;
      if (!empId) return;
      const count = this.activeMessages.length;
      const hasPending = Boolean(this.activeMessages.at(-1)?.pending);

      if (opening && count && !hasPending) {
        const saved = this.getSavedReadCount(empId);
        if (saved !== null && saved > 0 && saved < count) {
          this.unreadIndex = saved;
        } else {
          this.unreadIndex = null;
          this.saveReadCount(empId, count);
        }
      }

      await markdownReady;
      await this.$nextTick();
      await new Promise((r) => requestAnimationFrame(r));
      const feed = this.$refs.chatFeed;
      if (!feed || this.activeEmployee?.id !== empId || this.detailTab !== "chat") return;

      if (!count || hasPending) {
        feed.scrollTop = feed.scrollHeight;
        this.chatAtBottom = true;
        this.hasNewBelow = false;
        return;
      }

      if (opening) {
        if (this.unreadIndex !== null) {
          // WhatsApp-style: open right at the first unread message.
          const divider = feed.querySelector(".unread-divider");
          if (divider) {
            feed.scrollTop = Math.max(0, divider.offsetTop - 16);
          }
          this.onChatScroll();
          return;
        }
        this.jumpToLatest();
        return;
      }

      if (this.chatAtBottom) {
        this.jumpToLatest();
      } else if (count > prevCount) {
        if (this.unreadIndex === null) this.unreadIndex = prevCount;
        this.hasNewBelow = true;
      }
    },

    updateQuotePopover() {
      if (this.view !== "employee" || !this.activeEmployee) {
        this.quoteBtn = null;
        return;
      }
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed || !sel.rangeCount) {
        this.quoteBtn = null;
        return;
      }
      const text = sel.toString().trim();
      if (!text) {
        this.quoteBtn = null;
        return;
      }
      const range = sel.getRangeAt(0);
      const startEl = selectionElement(range.startContainer);
      const endEl = selectionElement(range.endContainer);
      if (
        !startEl?.closest(".msg, .user-message, .blog-body") ||
        startEl.closest("time, button") ||
        !endEl?.closest(".reading-column, .journal")
      ) {
        this.quoteBtn = null;
        return;
      }
      const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0 || r.height > 0);
      const rect = rects[0] || range.getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) {
        this.quoteBtn = null;
        return;
      }
      const pad = 56;
      const x = Math.min(Math.max(rect.left + rect.width / 2, pad), window.innerWidth - pad);
      const below = rect.top < 56;
      this.quoteBtn = { text, x, y: below ? rect.bottom : rect.top, below };
    },

    async insertQuote() {
      const selected = this.quoteBtn?.text;
      if (!selected || !this.activeEmployee) return;
      const quoted = formatBlockquote(selected);
      const draft = this.activeChatDraft();
      const existing = draft.text || "";
      const prefix = existing
        ? existing.endsWith("\n\n")
          ? existing
          : existing.endsWith("\n")
            ? `${existing}\n`
            : `${existing}\n\n`
        : "";
      draft.text = `${prefix}${quoted}\n\n`;
      this.quoteBtn = null;
      window.getSelection()?.removeAllRanges();
      if (this.detailTab !== "chat") {
        this.detailTab = "chat";
      }
      await this.$nextTick();
      const input = this.$refs.chatInput;
      if (input && !input.disabled) {
        input.focus();
        const pos = draft.text.length;
        input.setSelectionRange(pos, pos);
        input.scrollTop = input.scrollHeight;
      }
    },

    onChatScroll() {
      this.quoteBtn = null;
      const feed = this.$refs.chatFeed;
      const empId = this.activeEmployee?.id;
      if (!feed || !empId) return;
      const atBottom = feed.scrollTop + feed.clientHeight >= feed.scrollHeight - 24;
      this.chatAtBottom = atBottom;
      if (atBottom && !this.activeMessages.at(-1)?.pending) {
        this.hasNewBelow = false;
        this.saveReadCount(empId, this.activeMessages.length);
      }
    },

    jumpToLatest() {
      const feed = this.$refs.chatFeed;
      const empId = this.activeEmployee?.id;
      if (feed) feed.scrollTop = feed.scrollHeight;
      this.chatAtBottom = true;
      this.hasNewBelow = false;
      if (empId && !this.activeMessages.at(-1)?.pending) {
        this.saveReadCount(empId, this.activeMessages.length);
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
        geminiKey: "",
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
            gemini_api_key: this.settingsDraft.geminiKey,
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
