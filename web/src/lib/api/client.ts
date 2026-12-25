export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter?: number;

  constructor(
    status: number,
    code: string,
    message?: string,
    retryAfter?: number,
  ) {
    super(message ?? code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export interface ApiFetchOptions extends RequestInit {
  /** Test hook: override fetch implementation. */
  fetchImpl?: typeof fetch;
}

export async function parseErrorResponse(response: Response): Promise<ApiError> {
  let code = `http_${response.status}`;
  let message: string | undefined;
  try {
    const data = (await response.json()) as {
      error?: string;
      message?: string;
    };
    if (typeof data.error === "string") code = data.error;
    if (typeof data.message === "string") message = data.message;
  } catch {
    // non-JSON error body: keep status-based code
  }
  const retryHeader = response.headers.get("retry-after");
  const retryAfter = retryHeader ? Number(retryHeader) : undefined;
  return new ApiError(response.status, code, message, retryAfter);
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const { fetchImpl = fetch, ...init } = options;
  let response: Response;
  try {
    response = await fetchImpl(path, {
      credentials: "same-origin",
      ...init,
      headers: {
        ...(init.body ? { "content-type": "application/json" } : {}),
        ...(init.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(0, "network_error", "Network error");
  }
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "未获取到身份信息，请通过网关登录。";
    if (error.status === 403) return "当前账号无权执行该操作。";
    if (error.status === 429) {
      return error.retryAfter
        ? `请求过于频繁，请 ${error.retryAfter} 秒后重试。`
        : "请求过于频繁，请稍后重试。";
    }
    if (error.status === 0) return "网络连接失败，请检查服务是否可用。";
    if (error.code === "rerun_unavailable") {
      return "该文档不支持单篇重跑（仅连接器接入的文档可重跑；手动上传文档请编辑后重新上传）。";
    }
    if (error.code === "upload_unavailable") {
      return "当前部署未启用文档上传功能。";
    }
    return error.message || `请求失败（${error.status}）`;
  }
  return error instanceof Error ? error.message : "发生未知错误";
}
