// Mirrors backend/app/api/schemas.py and errors.py.

export interface Citation {
  rank: number | null;
  score: number | null;
  chunk_id: string;
  episode_slug: string;
  title: string;
  guest: string | null;
  source_url: string | null;
  chunk_index: number;
  content: string;
}

// "markers"  -> answer carried [n] markers; label the block "Sources cited"
// "fallback" -> no markers; these are the passages the model was given: "Sources consulted"
// null       -> no citations at all (user message, or an honest decline)
export type CitationsSource = "markers" | "fallback" | null;

export interface Message {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  provider: string | null;
  model: string | null;
  latency_ms: number | null;
  token_count: number | null;
  created_at: string;
  artifact_id: string | null;
  citations: Citation[];
  citations_source: CitationsSource;
}

export interface Artifact {
  id: string;
  session_id: string;
  message_id: string | null;
  type: "markdown" | "html";
  title: string | null;
  content: string;
  created_at: string;
}

export interface Session {
  id: string;
  title: string | null;
  provider: string | null;
  model: string | null;
  created_at: string;
  updated_at: string;
}

export interface SessionDetail extends Session {
  messages: Message[];
}

export interface ChatResponse {
  message: Message;
  grounded: boolean;
}

export interface ProviderInfo {
  available: boolean;
  model: string;
  detail: string | null;
}

export interface Config {
  provider: string;
  effective_provider: string;
  model: string;
  fallback_active: boolean;
  providers: Record<string, ProviderInfo>;
}

export interface DeepHealthComponent {
  status: string;
  detail?: string | null;
  [k: string]: unknown;
}

export interface DeepHealth {
  status: string;
  components: Record<string, DeepHealthComponent>;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  detail: string | null;
  request_id: string | null;
}

export class ApiError extends Error {
  code: string;
  detail: string | null;
  status: number;
  requestId: string | null;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || body.code);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.detail = body.detail;
    this.requestId = body.request_id;
  }
}
