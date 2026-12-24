import { ApiError, parseErrorResponse } from "./client";
import type { Citation } from "./types";

export interface SentenceEvent {
  sentence_index: number;
  text: string;
  citations: Citation[];
}

export interface RefusalEvent {
  text: string;
}

export interface DoneEvent {
  session_id: string;
  query_id: string;
  answer_id: string;
  refused: boolean;
  citations: Citation[];
}

export interface StreamErrorEvent {
  error: string;
}

export interface AskStreamPayload {
  tenant_id: string;
  question: string;
  session_id?: string;
  history?: string[];
  lang?: string;
}

export interface StreamHandlers {
  onSentence?: (event: SentenceEvent) => void;
  onRefusal?: (event: RefusalEvent) => void;
  onDone?: (event: DoneEvent) => void;
  onError?: (event: StreamErrorEvent) => void;
}

export async function streamAsk(
  payload: AskStreamPayload,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch("/v1/ask/stream", {
      method: "POST",
      credentials: "same-origin",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") return;
    throw new ApiError(0, "network_error", "Network error");
  }
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream")) {
    throw await parseErrorResponse(response);
  }
  if (!response.body) {
    throw new ApiError(0, "network_error", "Empty stream body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const dispatch = (block: string) => {
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!dataLines.length) return;
    let data: unknown;
    try {
      data = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "sentence") {
      handlers.onSentence?.(data as SentenceEvent);
    } else if (eventName === "refusal") {
      handlers.onRefusal?.(data as RefusalEvent);
    } else if (eventName === "done") {
      handlers.onDone?.(data as DoneEvent);
    } else if (eventName === "error") {
      handlers.onError?.(data as StreamErrorEvent);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      dispatch(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) dispatch(buffer);
}
