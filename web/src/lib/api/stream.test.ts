import { afterEach, describe, expect, it, vi } from "vitest";

import { streamAsk } from "./stream";

function sseResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "content-type": "text/event-stream; charset=utf-8" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("streamAsk", () => {
  it("parses sentence, refusal and done SSE events", async () => {
    const body = [
      'event: sentence\ndata: {"sentence_index":0,"text":"答案一。","citations":[{"chunk_id":"c1","sentence_index":0}]}\n\n',
      'event: refusal\ndata: {"text":"无法回答"}\n\n',
      'event: done\ndata: {"session_id":"s1","query_id":"q1","answer_id":"a1","refused":false,"citations":[]}\n\n',
    ];
    vi.stubGlobal("fetch", vi.fn(async () => sseResponse(body)));
    const sentences: string[] = [];
    let done = false;
    await streamAsk(
      { tenant_id: "default", question: "hi" },
      {
        onSentence: (event) => sentences.push(event.text),
        onDone: () => {
          done = true;
        },
      },
    );
    expect(sentences).toEqual(["答案一。"]);
    expect(done).toBe(true);
  });

  it("splits an SSE event across network chunks", async () => {
    const full = 'event: sentence\ndata: {"sentence_index":0,"text":"分片","citations":[]}\n\n';
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => sseResponse([full.slice(0, 10), full.slice(10)])),
    );
    const texts: string[] = [];
    await streamAsk(
      { tenant_id: "default", question: "hi" },
      { onSentence: (event) => texts.push(event.text) },
    );
    expect(texts).toEqual(["分片"]);
  });

  it("throws ApiError for JSON error responses", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ error: "missing_principal" }), {
          status: 401,
          headers: { "content-type": "application/json" },
        }),
      ),
    );
    await expect(
      streamAsk({ tenant_id: "default", question: "hi" }, {}),
    ).rejects.toMatchObject({ status: 401, code: "missing_principal" });
  });
});
