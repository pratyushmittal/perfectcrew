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

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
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

function renderMarkdownHtml(text, employeeId) {
  const baseFileUrl = employeeId ? `/api/employees/${employeeId}/files/blog/` : "";
  const lines = String(text || "").split("\n");
  const htmlParts = [];
  let inList = false;

  const formatInline = (line) => {
    let out = escapeHtml(line);
    if (baseFileUrl) {
      out = out.replace(
        /!\[([^\]]*)\]\((?!https?:\/\/|\/)([^)\s]+)\)/g,
        `<img src="${baseFileUrl}$2" alt="$1" />`
      );
    }
    out = out.replace(
      /!\[([^\]]*)\]\((\/api\/employees\/[^)\s]+)\)/g,
      '<img src="$2" alt="$1" />'
    );
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    return out;
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const bulletMatch = line.match(/^\s*[-*]\s+(.+)$/);
    if (bulletMatch) {
      if (!inList) {
        htmlParts.push('<ul class="blog-list">');
        inList = true;
      }
      htmlParts.push(`<li>${formatInline(bulletMatch[1])}</li>`);
      continue;
    }
    if (inList) {
      htmlParts.push("</ul>");
      inList = false;
    }
    if (!line.trim()) continue;
    if (line.startsWith("### ")) {
      htmlParts.push(`<h4>${formatInline(line.slice(4))}</h4>`);
    } else if (line.startsWith("## ")) {
      htmlParts.push(`<h3>${formatInline(line.slice(3))}</h3>`);
    } else if (line.startsWith("# ")) {
      htmlParts.push(`<h2>${formatInline(line.slice(2))}</h2>`);
    } else {
      htmlParts.push(`<p>${formatInline(line)}</p>`);
    }
  }
  if (inList) htmlParts.push("</ul>");
  return htmlParts.join("");
}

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

const STARTER_BRIEFS = [
  {
    label: "Security Officer",
    avatar_id: 0,
    job_description:
      "Monitor our local application and server logs, audit repository configs for exposed secrets or misconfigurations, and keep security hygiene tight.",
    current_struggle:
      "Nobody checks logs or security configs regularly until something breaks or alerts go off.",
    success_definition:
      "Daily clear summary of log anomalies or config risks, zero leaked secrets, and immediate alerts for anything urgent.",
  },
  {
    label: "Social Media Manager",
    avatar_id: 2,
    job_description:
      "Grow our X (Twitter) presence toward 10,000 followers by drafting engaging posts, researching trending conversations to reply to, and creating visuals.",
    current_struggle:
      "We go weeks without posting, miss relevant replies in our niche, and spend too much time thinking of content ideas.",
    success_definition:
      "Consistent daily high-signal post drafts, curated replies to key voices in our niche, and steadily rising engagement and follower growth.",
  },
  {
    label: "Finance Officer",
    avatar_id: 3,
    job_description:
      "Track expenses, subscriptions, invoices, and burn rate from our exported statements and financial folders.",
    current_struggle:
      "Expenses are scattered across CSVs and receipts; we don't catch duplicate subscriptions or spend spikes quickly.",
    success_definition:
      "Clean weekly spend summary, flagged anomalies or unused subscriptions, and up-to-date monthly runway estimate.",
  },
];

function perfectCrewApp() {
  const savedScene = localStorage.getItem("perfectcrew.scene");
  const initialScene = SCENES.some((s) => s.id === savedScene) ? savedScene : "loft";
  const savedLayout = localStorage.getItem("perfectcrew.layout") === "roster" ? "roster" : "scene";

  return {
    view: "office", // office | hire | candidates | permissions | employee
    officeLayout: savedLayout, // scene | roster
    scenes: SCENES,
    sceneId: initialScene,
    rosterQuery: "",
    rosterStatus: "",
    detailTab: "blog", // blog | chat

    loading: false,
    error: "",
    notice: "",

    config: null,
    settingsDraft: {
      openrouterKey: "",
      openaiKey: "",
      about: "",
    },
    savingSettings: false,
    savingAvatar: false,

    employees: [],
    pollTimer: null,

    starters: STARTER_BRIEFS,
    brief: {
      job_description: "",
      current_struggle: "",
      success_definition: "",
    },
    candidates: [],
    hiringCandidateId: null,

    activeEmployee: null,
    activeBlogEntries: [],
    activeMessages: [],
    connectingMcpId: null,
    openingBrowserId: null,
    newDir: { label: "", path: "", access_mode: "read" },
    newMcp: { name: "", url: "", oauth: true },
    newBrowser: { name: "", url: "" },
    showAddDir: false,
    showAddMcp: false,
    showAddBrowser: false,

    chatInput: "",
    sendingChat: false,

    async init() {
      await Promise.all([this.loadConfig(), this.loadEmployees()]);
      this.pollTimer = setInterval(() => this.pollBackground(), 4000);
    },

    currentScene() {
      return this.scenes.find((s) => s.id === this.sceneId) || this.scenes[0];
    },

    stepScene(delta) {
      const idx = this.scenes.findIndex((s) => s.id === this.sceneId);
      const next = (idx + delta + this.scenes.length) % this.scenes.length;
      this.sceneId = this.scenes[next].id;
      localStorage.setItem("perfectcrew.scene", this.sceneId);
    },

    setOfficeLayout(layout) {
      this.officeLayout = layout;
      localStorage.setItem("perfectcrew.layout", layout);
    },

    sceneCast() {
      const spots = this.currentScene().spots;
      const people = this.employees.length ? this.employees : this.starters;
      return people.map((person, idx) => {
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
      if (!this.employees.length) {
        return this.starters.filter((s) => !q || s.label.toLowerCase().includes(q));
      }
      return this.employees.filter((emp) => {
        if (this.rosterStatus && emp.status !== this.rosterStatus) return false;
        if (!q) return true;
        return [emp.name, emp.role_title, emp.model_name]
          .some((val) => String(val || "").toLowerCase().includes(q));
      });
    },

    rosterSummary() {
      const shown = this.filteredDirectory().length;
      if (!this.employees.length) {
        return `${shown} starter role${shown === 1 ? "" : "s"}`;
      }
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
      if (!this.activeEmployee || this.savingAvatar) return;
      this.savingAvatar = true;
      try {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/avatar`, {
          method: "PATCH",
          body: JSON.stringify({ avatar_id: avatarId }),
        });
        this.activeEmployee = data.employee;
        this.$refs.picker?.close();
        await this.loadEmployees();
      } catch (err) {
        this.error = err.message;
      } finally {
        this.savingAvatar = false;
      }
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

    workingCount() {
      return this.employees.filter((e) => e.status === "working").length;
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
      if (this.view === "office" || this.workingCount() > 0) {
        await this.loadEmployees();
      }
      if (this.view === "employee" && this.activeEmployee && !this.sendingChat) {
        try {
          const data = await this.api(`/api/employees/${this.activeEmployee.id}`);
          this.activeEmployee = data.employee;
          this.activeBlogEntries = data.blog_entries || [];
          this.activeMessages = historyToMessages(data.history || []);
        } catch (_) {}
      }
    },

    goOffice() {
      this.error = "";
      this.notice = "";
      this.view = "office";
      this.loadEmployees();
    },

    goHire(starter = null) {
      this.error = "";
      this.notice = "";
      this.candidates = [];
      if (starter) {
        this.applyStarter(starter);
      }
      this.view = "hire";
    },

    applyStarter(starter) {
      this.brief.job_description = starter.job_description;
      this.brief.current_struggle = starter.current_struggle;
      this.brief.success_definition = starter.success_definition;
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
      this.loading = true;
      try {
        const data = await this.api("/api/hire/audition", {
          method: "POST",
          body: JSON.stringify(this.brief),
        });
        this.candidates = data.candidates || [];
        this.view = "candidates";
      } catch (err) {
        this.error = err.message;
      } finally {
        this.loading = false;
      }
    },

    async hireCandidate(candidate) {
      this.error = "";
      this.hiringCandidateId = candidate.id;
      try {
        const data = await this.api("/api/hire/select", {
          method: "POST",
          body: JSON.stringify({ employee_id: candidate.id }),
        });
        this.activeEmployee = data.employee;
        this.view = "permissions";
        await this.loadEmployees();
      } catch (err) {
        this.error = err.message;
      } finally {
        this.hiringCandidateId = null;
      }
    },

    async openEmployee(emp) {
      this.error = "";
      this.notice = "";
      try {
        const data = await this.api(`/api/employees/${emp.id}`);
        this.activeEmployee = data.employee;
        this.activeBlogEntries = data.blog_entries || [];
        this.activeMessages = historyToMessages(data.history || []);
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

    openPermissionsForActive() {
      this.error = "";
      this.notice = "";
      this.view = "permissions";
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
      if (!this.newDir.label.trim() || !this.newDir.path.trim()) return;
      const id = "dir_" + Math.random().toString(36).slice(2, 7);
      this.activeEmployee.permissions.directories.push({
        id,
        label: this.newDir.label.trim(),
        why_needed: "Added manually",
        access_mode: this.newDir.access_mode,
        path: this.newDir.path.trim(),
        granted: true,
      });
      this.newDir = { label: "", path: "", access_mode: "read" };
      this.showAddDir = false;
      this.savePermissions(true);
    },

    addCustomMcp() {
      if (!this.newMcp.name.trim()) return;
      const id = this.newMcp.name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_|_$/g, "") || ("mcp_" + Math.random().toString(36).slice(2, 6));
      this.activeEmployee.permissions.mcp_servers.push({
        id,
        name: this.newMcp.name.trim(),
        why_needed: "Added manually",
        url: this.newMcp.url.trim(),
        oauth: this.newMcp.oauth,
        enabled: false,
        connected: false,
        discovered_tools: [],
        last_error: "",
      });
      this.newMcp = { name: "", url: "", oauth: true };
      this.showAddMcp = false;
      this.savePermissions(true);
    },

    addCustomBrowserLogin() {
      if (!this.newBrowser.name.trim() || !this.newBrowser.url.trim()) return;
      const id = this.newBrowser.name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_|_$/g, "") || ("site_" + Math.random().toString(36).slice(2, 6));
      if (!this.activeEmployee.permissions.browser_logins) {
        this.activeEmployee.permissions.browser_logins = [];
      }
      this.activeEmployee.permissions.browser_logins.push({
        id,
        name: this.newBrowser.name.trim(),
        url: this.newBrowser.url.trim(),
        why_needed: "Added manually",
        granted: false,
      });
      this.newBrowser = { name: "", url: "" };
      this.showAddBrowser = false;
      this.savePermissions(true);
    },

    async openBrowserForLogin(login) {
      if (!this.activeEmployee) return;
      this.error = "";
      this.notice = "";
      this.openingBrowserId = login.id;
      try {
        await this.savePermissions(true);
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/browser/open`,
          {
            method: "POST",
            body: JSON.stringify({ login_id: login.id, url: login.url }),
          }
        );
        this.activeEmployee = data.employee;
        this.notice = `Opened ${this.activeEmployee.name}'s Chrome profile at ${login.url}. Sign in there and leave Chrome open.`;
      } catch (err) {
        this.error = err.message;
      } finally {
        this.openingBrowserId = null;
      }
    },

    async openActiveBrowser() {
      if (!this.activeEmployee) return;
      this.error = "";
      this.notice = "";
      this.openingBrowserId = "sidebar";
      try {
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/browser/open`,
          { method: "POST", body: JSON.stringify({}) }
        );
        this.activeEmployee = data.employee;
        this.notice = `Opened ${this.activeEmployee.name}'s Chrome profile (${data.cdp_url}).`;
      } catch (err) {
        this.error = err.message;
      } finally {
        this.openingBrowserId = null;
      }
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
      this.error = "";
      this.notice = "";
      this.connectingMcpId = server.id;
      try {
        const data = await this.api(
          `/api/employees/${this.activeEmployee.id}/mcp/${server.id}/connect`,
          {
            method: "POST",
            body: JSON.stringify({ server }),
          }
        );
        this.activeEmployee = data.employee;
        this.notice = `Connected to ${server.name} (${data.tools.length} tools discovered).`;
      } catch (err) {
        this.error = err.message;
        try {
          const latest = await this.api(`/api/employees/${this.activeEmployee.id}`);
          this.activeEmployee = latest.employee;
        } catch (_) {}
      } finally {
        this.connectingMcpId = null;
      }
    },

    async startDay1() {
      this.error = "";
      if (!(await this.savePermissions(true))) return;
      this.loading = true;
      try {
        await this.api(`/api/employees/${this.activeEmployee.id}/day1`, {
          method: "POST",
        });
        this.view = "office";
        await this.loadEmployees();
        this.notice = `${this.activeEmployee.name} has started Day 1! Click their avatar anytime to watch progress.`;
      } catch (err) {
        this.error = err.message;
      } finally {
        this.loading = false;
      }
    },

    async sendChat() {
      const text = this.chatInput.trim();
      if (!text || this.sendingChat || !this.activeEmployee) return;
      this.error = "";
      this.sendingChat = true;
      this.chatInput = "";
      this.activeMessages.push({
        id: "tmp_" + Date.now(),
        role: "user",
        content: text,
        timestamp: new Date().toISOString(),
      });
      this.$nextTick(() => this.scrollChatBottom());
      try {
        const data = await this.api(`/api/employees/${this.activeEmployee.id}/chat`, {
          method: "POST",
          body: JSON.stringify({ message: text }),
        });
        this.activeEmployee = data.employee;
        this.activeBlogEntries = data.blog_entries || this.activeBlogEntries;
        this.activeMessages = historyToMessages(data.history || []);
        this.$nextTick(() => this.scrollChatBottom());
      } catch (err) {
        this.error = err.message;
      } finally {
        this.sendingChat = false;
      }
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
            schedule_minutes: Number(this.activeEmployee.schedule_minutes) || 60,
            schedule_enabled: Boolean(this.activeEmployee.schedule_enabled),
          }),
        });
        this.activeEmployee = data.employee;
        this.notice = "Schedule updated.";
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
        openrouterKey: cfg.openrouter_api_key || "",
        openaiKey: cfg.openai_api_key || "",
        about: cfg.about || "",
      };
      this.$refs.settings?.showModal();
    },

    async saveSettings() {
      this.savingSettings = true;
      this.error = "";
      try {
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
      } catch (err) {
        this.error = err.message;
      } finally {
        this.savingSettings = false;
      }
    },

    renderMd(text) {
      return renderMarkdownHtml(text, this.activeEmployee?.id);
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
      if (status === "onboarding") return "pill pill-onboarding";
      if (status === "error") return "pill pill-error";
      return "pill pill-active";
    },
  };
}
