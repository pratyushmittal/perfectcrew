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

function historyToMessages(history) {
  const messages = [];
  for (let i = 0; i < (history || []).length; i++) {
    const item = history[i];
    if (!item || typeof item !== "object") continue;
    const role = item.role;
    const type = item.type;
    const timestamp = item.timestamp || "";
    if (role === "system") {
      const text = extractHistoryText(item.content);
      if (text) messages.push({ id: `m-${i}`, role: "system", content: text, timestamp });
    } else if (role === "user") {
      const text = extractHistoryText(item.content);
      if (HIDDEN_USER_PREFIXES.some((p) => text.startsWith(p))) continue;
      if (text) messages.push({ id: `m-${i}`, role: "user", content: text, timestamp });
    } else if (role === "assistant" || type === "message") {
      const text = formatAssistantHistoryText(extractHistoryText(item.content));
      if (text) messages.push({ id: `m-${i}`, role: "assistant", content: text, timestamp });
    } else if (type === "function_call") {
      const name = item.name || "tool";
      const args = item.arguments || "{}";
      let summary = name;
      try {
        const parsed = JSON.parse(args);
        if (parsed && typeof parsed.intent === "string" && parsed.intent.trim()) {
          summary = `${name} — ${parsed.intent.trim()}`;
        }
      } catch (_) {}
      messages.push({
        id: `m-${i}`,
        role: "tool",
        tool_name: summary,
        content: `Tool call: ${name}\n\n${args}`,
        timestamp,
      });
    }
  }
  return messages;
}

const markdownReady = window.markdown.ready();

function parseMarkdown(text) {
  let src = String(text || "");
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

function perfectCrewApp() {
  const savedScene = localStorage.getItem("perfectcrew.scene");
  const initialScene = SCENES.some((s) => s.id === savedScene) ? savedScene : "loft";
  const savedLayout = localStorage.getItem("perfectcrew.layout") === "roster" ? "roster" : "scene";

  return {
    view: "office", // office | hire | candidates | permissions | employee
    officeLayout: savedLayout, // scene | roster
    sceneId: initialScene,
    rosterQuery: "",
    rosterStatus: "",
    detailTab: "blog", // blog | chat

    busy: {}, // per-action in-flight flags (e.g. "audition", "chat:<id>", "mcp:<id>")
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
    adding: "", // "" | "mcp" | "browser" | "dir"
    draft: {},
    chatInput: "",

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
      return Boolean(emp && (emp.status === "working" || this.isBusy(`chat:${emp.id}`)));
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
      const polledId = this.activeEmployee?.id;
      if (this.view === "employee" && polledId && !this.isBusy(`chat:${polledId}`)) {
        try {
          const data = await this.api(`/api/employees/${polledId}`);
          if (
            this.view === "employee" &&
            this.activeEmployee?.id === polledId &&
            !this.isBusy(`chat:${polledId}`)
          ) {
            this.activeEmployee = data.employee;
            this.activeBlogEntries = data.blog_entries || [];
            this.activeMessages = historyToMessages(data.history || []);
          }
        } catch (_) {}
      }
    },

    goOffice() {
      this.error = "";
      this.notice = "";
      this.adding = "";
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
      this.error = "";
      this.notice = "";
      this.adding = "";
      try {
        const data = await this.api(`/api/employees/${emp.id}`);
        this.activeEmployee = data.employee;
        this.activeBlogEntries = data.blog_entries || [];
        this.activeMessages = historyToMessages(data.history || []);
        this.chatInput = "";
        if (this.activeEmployee.status === "onboarding") {
          this.view = "permissions";
        } else {
          this.detailTab = "blog";
          this.view = "employee";
        }
      } catch (err) {
        this.error = err.message;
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

    async sendChat() {
      const text = this.chatInput.trim();
      const empId = this.activeEmployee?.id;
      if (!text || !empId || this.isActiveBusy()) return;
      this.chatInput = "";
      this.activeMessages.push({
        id: "tmp_" + Date.now(),
        role: "user",
        content: text,
        timestamp: new Date().toISOString(),
      });
      this.$nextTick(() => this.scrollChatBottom());
      await this.runBusy(`chat:${empId}`, async () => {
        const data = await this.api(`/api/employees/${empId}/chat`, {
          method: "POST",
          body: JSON.stringify({ message: text }),
        });
        if (this.activeEmployee?.id === empId) {
          this.activeEmployee = data.employee;
          this.activeBlogEntries = data.blog_entries || this.activeBlogEntries;
          this.activeMessages = historyToMessages(data.history || []);
          this.$nextTick(() => this.scrollChatBottom());
        }
        await this.loadEmployees();
      });
    },

    async triggerManualCheckin() {
      if (!this.activeEmployee) return;
      this.error = "";
      try {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/checkin`, {
          method: "POST",
        });
        this.activeEmployee = data.employee;
        this.notice = `${this.activeEmployee.name} is running a fresh check-in...`;
      } catch (err) {
        this.error = err.message;
      }
    },

    async saveSchedule() {
      if (!this.activeEmployee) return;
      try {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/schedule`, {
          method: "PATCH",
          body: JSON.stringify({
            schedule_enabled: Boolean(this.activeEmployee.schedule_enabled),
          }),
        });
        this.activeEmployee = data.employee;
        this.notice = "Schedule updated.";
      } catch (err) {
        this.error = err.message;
      }
    },

    async dismissAttention() {
      if (!this.activeEmployee) return;
      this.error = "";
      try {
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/attention`,
          { method: "DELETE" }
        );
        this.activeEmployee = data.employee;
        await this.loadEmployees();
      } catch (err) {
        this.error = err.message;
      }
    },

    async removeActiveEmployee() {
      if (!this.activeEmployee) return;
      try {
        await this.api(`/api/employees/${this.activeEmployee.id}`, { method: "DELETE" });
        this.activeEmployee = null;
        this.goOffice();
      } catch (err) {
        this.error = err.message;
      }
    },

    scrollChatBottom() {
      const el = document.getElementById("chat-feed");
      if (el) el.scrollTop = el.scrollHeight;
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
