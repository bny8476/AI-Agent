import { describe, it, expect, vi, afterEach } from "vitest";
import {
  downloadConversation,
  sanitizeConversationFilename,
  serializeConversationToJson,
  serializeConversationToMarkdown,
} from "../utils/conversationExport";
import { ConversationRecord, PersistedMessage } from "../services/conversations";

const SAMPLE_CONV: ConversationRecord = {
  conversation_id: "conv-1",
  project_id: null,
  user_id: "user-1",
  mode: "chat",
  title: 'Project: "Alpha" / Notes?',
  archived: false,
  pinned: false,
  created_at: "2026-12-28T10:00:00Z",
  updated_at: "2026-12-28T10:05:00Z",
};

const SAMPLE_MESSAGES: PersistedMessage[] = [
  {
    message_id: "m1",
    conversation_id: "conv-1",
    role: "user",
    content: "How do I write a code block?",
    model: null,
    created_at: "2026-12-28T10:01:00Z",
  },
  {
    message_id: "m2",
    conversation_id: "conv-1",
    role: "assistant",
    content: "Here:\n```ts\nconst x = 1;\n```",
    model: "qwen3:0.6b",
    sources: [
      { title: "Docs", url: "https://example.com/docs?q=a b", snippet: "s" },
      { title: "Bad", url: "javascript:alert(1)", snippet: "x" },
    ],
    branches: [
      {
        branch_id: "b1",
        branch_index: 0,
        content: "alt",
        created_at: "2026-12-28T10:02:00Z",
      },
    ],
    created_at: "2026-12-28T10:02:00Z",
  },
];

describe("conversationExport", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sanitizes Windows-invalid characters, trailing spaces/dots, Unicode, and empty titles", () => {
    expect(sanitizeConversationFilename('a<b>c:d"e/f\\g|h?i*...  ', "json")).toBe("abcdefghi.json");
    expect(sanitizeConversationFilename("   ...   ", "md")).toBe("conversation.md");
    expect(sanitizeConversationFilename("日本語チャット", "md")).toBe("日本語チャット.md");
  });

  it("serializes conversation and messages to valid JSON without mutating inputs", () => {
    const convCopy = structuredClone(SAMPLE_CONV);
    const msgsCopy = structuredClone(SAMPLE_MESSAGES);
    const raw = serializeConversationToJson(SAMPLE_CONV, SAMPLE_MESSAGES);
    const parsed = JSON.parse(raw);

    expect(parsed.exported_at).toBeTruthy();
    expect(parsed.conversation.conversation_id).toBe("conv-1");
    expect(parsed.messages).toHaveLength(2);
    expect(parsed.messages[1].branches).toHaveLength(1);
    expect(parsed.messages[1].sources).toHaveLength(2);
    expect(SAMPLE_CONV).toEqual(convCopy);
    expect(SAMPLE_MESSAGES).toEqual(msgsCopy);
  });

  it("serializes conversation to Markdown with roles, timestamps, safe fences, and safe URLs", () => {
    const md = serializeConversationToMarkdown(SAMPLE_CONV, SAMPLE_MESSAGES);
    expect(md).toContain('# Project: "Alpha" / Notes?');
    expect(md).toContain("## User");
    expect(md).toContain("## Assistant");
    expect(md).toContain("````");
    expect(md).toContain("[Docs](https://example.com/docs?q=a%20b)");
    expect(md).not.toContain("javascript:alert(1)");

    const emptyMd = serializeConversationToMarkdown({ ...SAMPLE_CONV, title: "" }, []);
    expect(emptyMd).toContain("# Untitled Conversation");
  });

  it("downloads conversation via Blob and revokes object URL", () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    const createSpy = vi.fn().mockReturnValue("blob:mock-url");
    const revokeSpy = vi.fn();
    URL.createObjectURL = createSpy;
    URL.revokeObjectURL = revokeSpy;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    try {
      const ok = downloadConversation("{}", "chat.json", "application/json;charset=utf-8");
      expect(ok).toBe(true);
      expect(createSpy).toHaveBeenCalledTimes(1);
      expect(clickSpy).toHaveBeenCalledTimes(1);
      expect(revokeSpy).toHaveBeenCalledWith("blob:mock-url");
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  it("returns false when browser download APIs fail or are unavailable", () => {
    const origCreate = URL.createObjectURL;
    URL.createObjectURL = (() => {
      throw new Error("boom");
    }) as typeof URL.createObjectURL;
    try {
      expect(downloadConversation("{}", "chat.json", "application/json;charset=utf-8")).toBe(false);
    } finally {
      URL.createObjectURL = origCreate;
    }
  });
});
