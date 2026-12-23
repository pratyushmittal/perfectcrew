// Conversation rendering, image previews and reading position for employee chat.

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

function toolActivity(item, id) {
  const name = item.name || "tool";
  const content = item.arguments || "{}";
  let intent;
  try { intent = JSON.parse(content)?.intent; } catch (_) {}
  const summary = typeof intent === "string" && intent.trim() ? `${name} — ${intent.trim()}` : name;
  return { id, summary, content };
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
      activity.push(toolActivity(item, id));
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
    // Older histories have no source marker, so infer the prompt from their text.
    const mayBePrompt = role === "user" && !item.from_chat && !images.length;
    const content = assistant ? formatAssistantHistoryText(text) : text;

    // Keep work in progress with its prompt until the final answer arrives.
    // The scheduler's follow-up exchange belongs to the completed check-in.
    if (!assistant) {
      scheduling = mayBePrompt && messages.length > 0 && text.startsWith("[Automated Schedule Check");
      if (mayBePrompt && HIDDEN_USER_PREFIXES.some((p) => text.startsWith(p))) continue;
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
    if (mayBePrompt && content.startsWith("[Automated Resume]") && previous?.role === "user") {
      previous.resumed = true;
      activity.push({ id, summary: "Resumed task", content });
      continue;
    }
    messages.push({
      id, role: assistant ? "assistant" : role, content, timestamp: item.timestamp || "", activity,
      images, prompt: mayBePrompt ? describePrompt(content) : null,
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
  if (!Number.isSafeInteger(saved?.read) || saved.read < 0 || !Number.isFinite(saved.offset)) saved = null;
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
      const sent = this.activeMessages.at(-1)?.pending;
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
      if (!visible || rendered === null || !feed?.clientHeight || document.hidden) return;
      const bottom = feed.scrollTop + feed.clientHeight;
      this.atBottom = bottom >= feed.scrollHeight - 2;
      // A rejected send must not count as a message the user has read.
      if (this.activeMessages.at(-1)?.pending) return;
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
