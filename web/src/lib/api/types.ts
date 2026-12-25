export interface Me {
  principal_id: string;
  tenant_id: string;
  roles: string[];
  channel: string;
}

export interface Citation {
  sentence_index: number;
  chunk_id: string | null;
  doc_id: string | null;
  page_no: number | null;
  section_path: string | null;
  clause_no: string | null;
  char_start: number | null;
  char_end: number | null;
  chunk_content_hash: string;
  chunk_version: string;
  doc_version: string;
}

export interface AskResponse {
  session_id: string;
  query_id: string;
  answer_id: string;
  text: string;
  refused: boolean;
  refusal_reason: string | null;
  citations: Citation[];
}

export interface HistoryItem {
  query_id: string;
  session_id: string | null;
  raw_text: string | null;
  answer_id: string | null;
  answer_text: string | null;
  refused: boolean;
  created_at: string;
}

export interface FavoriteRecord {
  tenant_id: string;
  principal_id: string;
  answer_id: string;
  query_id: string | null;
  answer_text: string | null;
  created_at: string;
}

export interface AnswerDetail {
  answer: {
    answer_id: string;
    query_id: string;
    text: string;
    refused: boolean;
    refusal_reason: string | null;
    model_name: string;
    model_version: string;
    latency_ms: number;
    created_at: string | null;
  };
  citations: Citation[];
}

export interface SourceRecord {
  source_id: string;
  tenant_id: string;
  source_type: string;
  display_name: string;
  config: Record<string, unknown>;
  capabilities: Record<string, unknown>;
  sync_policy: string;
  sync_interval_sec: number | null;
  scope_rules: Record<string, unknown>;
  trust_tier: string;
  audience: string;
  status: string;
  authorization_basis: string | null;
  usage_scope: string | null;
}

export interface DocumentSummary {
  doc_id: string;
  tenant_id: string;
  source_id: string;
  external_id: string;
  title: string;
  status: string;
  audience: string;
  doc_type: string | null;
  department: string | null;
  version: string;
  chunk_count: number;
}

export interface DocumentChunk {
  chunk_id: string;
  seq: number;
  content: string;
  content_hash: string;
  version: string;
  char_start: number;
  char_end: number;
  page_no: number | null;
  section_path: string | null;
  clause_no: string | null;
}

export interface DocumentDetail extends DocumentSummary {
  chunks: DocumentChunk[];
}

export interface UploadResult {
  doc_id: string;
  status: string;
  created: boolean;
  error: string | null;
}

export interface FeedbackRecord {
  feedback_id: string;
  tenant_id: string;
  answer_id: string;
  principal_id: string;
  rating: number;
  reason: string | null;
  status: string;
  assigned_to: string | null;
  resolution_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface UsageMetrics {
  questions: number;
  active_users: number;
  answered: number;
  refused: number;
  resolved_rate: number;
  downvotes: number;
  upvotes: number;
  expert_consultations: number;
  avg_latency_ms: number | null;
}

export interface UsageRow extends UsageMetrics {
  key: string;
}

export interface UsageReport {
  summary: UsageMetrics;
  rows: UsageRow[];
  group_by: string | null;
  filters: {
    from: string | null;
    to: string | null;
    department: string | null;
    scenario: string | null;
  };
}

export interface MonitorSnapshot {
  health: {
    status: string;
    database: string;
    checked_at: string;
  };
  window_minutes: number;
  queues: {
    running_syncs: number;
    failed_syncs_in_window: number;
    pending_erasure_scopes: number;
    error_sources: number;
  };
  resources: {
    cpu: {
      load_avg_1m: number | null;
      load_avg_5m: number | null;
      load_avg_15m: number | null;
      cpu_count: number | null;
      load_per_core: number | null;
    };
    gpu: Record<string, unknown> | unknown[];
  };
  latency: {
    samples: number;
    avg_latency_ms: number | null;
    p95_latency_ms: number | null;
    avg_ttft_ms: number | null;
    p95_ttft_ms: number | null;
  };
}
