import { ConversationRecord, PersistedMessage } from "../services/conversations";

export type ExportExtension = "json" | "md";

function _safeFenceForContent(content: string): string {
  const matches = content.match(/`{3,}/g);
  if (!matches) {
    return "```";
  }
  const maxLen = Math.max(...matches.map((m) => m.length));
  return "`".repeat(maxLen + 1);
}

function _isSafeHttpUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function sanitizeConversationFilename(title: string, extension: ExportExtension): string {
  const cleaned = title
    .replace(/[<>:"/\\|?*]/g, "")
    .replace(/[\s.]+$/g, "")
    .trim();
  const base = cleaned || "conversation";
  const ext = `.${extension}`;
  return base.toLowerCase().endsWith(ext) ? base : `${base}${ext}`;
}

export function serializeConversationToJson(
  conversation: ConversationRecord,
  messages: PersistedMessage[],
): string {
  const payload = {
    exported_at: new Date().toISOString(),
    conversation: { ...conversation },
    messages: messages.map((m) => ({
      ...m,
      sources: m.sources ? m.sources.map((s) => ({ ...s })) : m.sources,
      branches: m.branches ? m.branches.map((b) => ({ ...b })) : m.branches,
    })),
  };
  return JSON.stringify(payload, null, 2);
}

export function serializeConversationToMarkdown(
  conversation: ConversationRecord,
  messages: PersistedMessage[],
): string {
  const title = (conversation.title || "").trim() || "Untitled Conversation";
  const lines: string[] = [
    `# ${title}`,
    "",
    `- **Mode:** ${conversation.mode}`,
    `- **Created:** ${conversation.created_at}`,
    `- **Updated:** ${conversation.updated_at}`,
    "",
  ];

  for (const msg of messages) {
    const roleLabel = msg.role === "user" ? "User" : "Assistant";
    lines.push(`## ${roleLabel}`);
    if (msg.created_at) {
      lines.push(`*${msg.created_at}*`);
      lines.push("");
    }
    const content = msg.content ?? "";
    if (content.includes("```")) {
      const fence = _safeFenceForContent(content);
      lines.push(fence);
      lines.push(content);
      lines.push(fence);
    } else {
      lines.push(content);
    }
    if (msg.sources && msg.sources.length > 0) {
      lines.push("");
      lines.push("**Sources:**");
      for (const src of msg.sources) {
        const label = (src.title || src.url || "Source").replace(/[\[\]]/g, "");
        if (src.url && _isSafeHttpUrl(src.url)) {
          lines.push(`- [${label}](${encodeURI(src.url)})`);
        } else {
          lines.push(`- ${label}`);
        }
      }
    }
    lines.push("");
  }

  return lines.join("\n").trimEnd() + "\n";
}

export function downloadConversation(
  content: string,
  filename: string,
  mimeType: string,
): boolean {
  if (
    typeof document === "undefined" ||
    typeof Blob === "undefined" ||
    typeof URL === "undefined" ||
    typeof URL.createObjectURL !== "function"
  ) {
    return false;
  }

  let objectUrl: string | null = null;
  let anchor: HTMLAnchorElement | null = null;
  try {
    const blob = new Blob([content], { type: mimeType });
    objectUrl = URL.createObjectURL(blob);
    anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    return true;
  } catch {
    return false;
  } finally {
    if (anchor && anchor.parentNode) {
      anchor.parentNode.removeChild(anchor);
    }
    if (objectUrl && typeof URL.revokeObjectURL === "function") {
      URL.revokeObjectURL(objectUrl);
    }
  }
}
