import { Dispatch, MutableRefObject, SetStateAction, useCallback } from "react";
import { sendChatMessage, sendChatMessageStream, StreamMetaEvent } from "../services/api";
import { notifyResponseReady } from "../utils/responseNotification";
import { isSaveChatHistoryEnabled, saveConversationMessage } from "../services/conversations";

export interface ChatTurnParams {
  convId: string | null;
  prompt: string;
  history: Array<{ role: "user" | "assistant"; content: string }>;
  model?: string;
  webSearch?: boolean;
}

export interface UseChatTurnOptions<TMessage extends { id: string; role: string; content: string }> {
  activeRequestIdRef: MutableRefObject<number>;
  abortControllerRef: MutableRefObject<AbortController | null>;
  ragMode: "off" | "documents" | "code" | "all";
  ragDocumentId: string | null;
  ragProjectId: string | null;
  setChatError: Dispatch<SetStateAction<string | null>>;
  setChatStatus: Dispatch<SetStateAction<"idle" | "sending" | "receiving" | "completed" | "error">>;
  setMessages: Dispatch<SetStateAction<TMessage[]>>;
}

export function isStreamingEnabled(): boolean {
  try {
    if (typeof localStorage === "undefined") return true;
    return localStorage.getItem("myai-streaming") !== "false";
  } catch {
    return true;
  }
}

export function useChatTurn<TMessage extends { id: string; role: string; content: string }>({
  activeRequestIdRef,
  abortControllerRef,
  ragMode,
  ragDocumentId,
  ragProjectId,
  setChatError,
  setChatStatus,
  setMessages,
}: UseChatTurnOptions<TMessage>) {
  const runChatTurn = useCallback(
    async (params: ChatTurnParams) => {
      const shouldPersistTurn = isSaveChatHistoryEnabled();
      const requestId = ++activeRequestIdRef.current;
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      setChatError(null);
      setChatStatus("sending");
      const assistantId = `assistant-${Date.now() + 1}`;
      let addedAssistant = false;
      let fullReply = "";
      let streamMeta: StreamMetaEvent = {};
      let finalModel = params.model || "Qwen3-0.6B";

      try {
        if (isStreamingEnabled()) {
          await sendChatMessageStream(
            {
              message: params.prompt,
              history: params.history,
              rag_mode: ragMode,
              rag_document_id:
                ragMode === "documents" || ragMode === "all" ? ragDocumentId : null,
              project_id:
                ragMode === "code" || ragMode === "all" ? ragProjectId : null,
              web_search: Boolean(params.webSearch),
            },
            {
              onMeta: (meta) => {
                if (activeRequestIdRef.current !== requestId) return;
                streamMeta = meta;
                if (meta.model) finalModel = meta.model;
              },
              onDelta: (delta) => {
                if (activeRequestIdRef.current !== requestId) return;
                fullReply += delta;
                if (!addedAssistant) {
                  addedAssistant = true;
                  setChatStatus("receiving");
                  setMessages((prev) => [
                    ...prev,
                    {
                      id: assistantId,
                      role: "assistant",
                      content: fullReply,
                      model: finalModel,
                      sources: streamMeta.web_search_used ? streamMeta.sources : undefined,
                      webSearchError: streamMeta.web_search_error ?? undefined,
                      ragUsed: streamMeta.rag_used,
                      ragError: streamMeta.rag_error ?? undefined,
                      createdAt: new Date().toISOString(),
                    } as unknown as TMessage,
                  ]);
                } else {
                  setMessages((prev) =>
                    prev.map((m) => (m.id === assistantId ? { ...m, content: fullReply } : m))
                  );
                }
              },
              onDone: (info) => {
                if (info.model) finalModel = info.model;
              },
            },
            controller.signal
          );
        } else {
          const res = await sendChatMessage(
            {
              message: params.prompt,
              mode: "chat",
              history: params.history,
              rag_mode: ragMode,
              rag_document_id:
                ragMode === "documents" || ragMode === "all" ? ragDocumentId : null,
              project_id:
                ragMode === "code" || ragMode === "all" ? ragProjectId : null,
              web_search: Boolean(params.webSearch),
            },
            controller.signal
          );
          if (activeRequestIdRef.current !== requestId) return;
          fullReply = res.reply || "";
          if (res.model) finalModel = res.model;
          streamMeta = {
            model: res.model,
            sources: res.sources,
            rag_used: res.rag_used,
            web_search_used: res.web_search_used,
            web_search_error: res.web_search_error,
            rag_error: res.rag_error,
          };
          if (fullReply) {
            addedAssistant = true;
            setChatStatus("receiving");
            setMessages((prev) => [
              ...prev,
              {
                id: assistantId,
                role: "assistant",
                content: fullReply,
                model: finalModel,
                sources: streamMeta.web_search_used ? streamMeta.sources : undefined,
                webSearchError: streamMeta.web_search_error ?? undefined,
                ragUsed: streamMeta.rag_used,
                ragError: streamMeta.rag_error ?? undefined,
                createdAt: new Date().toISOString(),
              } as unknown as TMessage,
            ]);
          }
        }

        if (activeRequestIdRef.current !== requestId) return;

        if (fullReply) {
          notifyResponseReady();
        }

        if (shouldPersistTurn && params.convId && fullReply) {
          const saved = await saveConversationMessage(params.convId, {
            role: "assistant",
            content: fullReply,
            model: finalModel,
            sources:
              streamMeta.sources && streamMeta.sources.length > 0
                ? streamMeta.sources
                : undefined,
            rag_used: Boolean(streamMeta.rag_used),
            web_search_used: Boolean(params.webSearch),
            rag_mode: ragMode !== "off" ? ragMode : undefined,
          });
          if (activeRequestIdRef.current === requestId) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, id: saved.message_id, createdAt: saved.created_at }
                  : m
              )
            );
          }
        }
      } catch (err) {
        if (addedAssistant) {
          setMessages((prev) => prev.filter((m) => m.id !== assistantId));
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (activeRequestIdRef.current === requestId) {
          setChatError(
            err instanceof Error ? err.message : "Failed to generate response"
          );
        }
      } finally {
        if (activeRequestIdRef.current === requestId) {
          abortControllerRef.current = null;
          setChatStatus("idle");
        }
      }
    },
    [
      activeRequestIdRef,
      abortControllerRef,
      ragMode,
      ragDocumentId,
      ragProjectId,
      setChatError,
      setChatStatus,
      setMessages,
    ]
  );

  return { runChatTurn };
}
