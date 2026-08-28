import {
  ApiError,
  Artifact,
  ChatResponse,
  Config,
  DeepHealth,
  Message,
  Session,
  SessionDetail,
} from "./types";

const BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    });
  } catch (e) {
    // Network-level failure: API process down, DNS, CORS preflight rejected.
    throw new ApiError(0, {
      code: "NETWORK_ERROR",
      message: "Could not reach the API server.",
      detail: e instanceof Error ? e.message : String(e),
      request_id: null,
    });
  }

  if (resp.status === 204) return undefined as T;

  const text = await resp.text();
  const data = text ? JSON.parse(text) : null;

  if (!resp.ok) {
    const body = data?.error ?? {
      code: `HTTP_${resp.status}`,
      message: `Request failed (${resp.status}).`,
      detail: null,
      request_id: resp.headers.get("x-request-id"),
    };
    throw new ApiError(resp.status, body);
  }
  return data as T;
}

export const api = {
  config: () => req<Config>("/api/config"),
  deepHealth: () => req<DeepHealth>("/health/deep"),

  listSessions: () =>
    req<{ sessions: Session[] }>("/api/sessions").then((r) => r.sessions),
  createSession: () =>
    req<Session>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getSession: (id: string) => req<SessionDetail>(`/api/sessions/${id}`),
  deleteSession: (id: string) =>
    req<void>(`/api/sessions/${id}`, { method: "DELETE" }),

  listMessages: (id: string) =>
    req<{ messages: Message[] }>(`/api/sessions/${id}/messages`).then(
      (r) => r.messages,
    ),
  sendMessage: (id: string, content: string) =>
    req<ChatResponse>(`/api/sessions/${id}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),

  getArtifact: (id: string) => req<Artifact>(`/api/artifacts/${id}`),
};

export { ApiError };
