import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, jsonBody } from "./client";
import type {
  AnswerDetail,
  DocumentDetail,
  DocumentSummary,
  FavoriteRecord,
  FeedbackRecord,
  HistoryItem,
  Me,
  MonitorSnapshot,
  SourceRecord,
  UploadResult,
  UsageReport,
} from "./types";

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: () => apiFetch<Me>("/v1/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function useHistory(limit = 50) {
  return useQuery({
    queryKey: ["history", limit],
    queryFn: async () => {
      const data = await apiFetch<{ history: HistoryItem[] }>(
        `/v1/history?limit=${limit}`,
      );
      return data.history;
    },
  });
}

export function useFavorites() {
  return useQuery({
    queryKey: ["favorites"],
    queryFn: async () => {
      const data = await apiFetch<{ favorites: FavoriteRecord[] }>("/v1/favorites");
      return data.favorites;
    },
  });
}

export function useAnswerDetail(answerId: string | null) {
  return useQuery({
    queryKey: ["answer", answerId],
    queryFn: () => apiFetch<AnswerDetail>(`/v1/answers/${encodeURIComponent(answerId!)}`),
    enabled: Boolean(answerId),
  });
}

export function useAddFavorite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { tenant_id: string; answer_id: string }) =>
      apiFetch("/v1/favorites", { method: "POST", body: jsonBody(input) }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["favorites"] }),
  });
}

export function useRemoveFavorite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (answerId: string) =>
      apiFetch(`/v1/favorites/${encodeURIComponent(answerId)}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["favorites"] }),
  });
}

export function useSubmitFeedback() {
  return useMutation({
    mutationFn: (input: {
      tenant_id: string;
      answer_id: string;
      rating: number;
      reason?: string;
    }) => apiFetch("/v1/feedback", { method: "POST", body: jsonBody(input) }),
  });
}

export function useSources() {
  return useQuery({
    queryKey: ["admin", "sources"],
    queryFn: async () => {
      const data = await apiFetch<{ sources: SourceRecord[] }>("/admin/sources");
      return data.sources;
    },
  });
}

export function useSourceMutations() {
  const queryClient = useQueryClient();
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["admin", "sources"] });
  const create = useMutation({
    mutationFn: (input: Record<string, unknown>) =>
      apiFetch("/admin/sources", { method: "POST", body: jsonBody(input) }),
    onSuccess: invalidate,
  });
  const update = useMutation({
    mutationFn: (input: { sourceId: string; fields: Record<string, unknown> }) =>
      apiFetch(`/admin/sources/${encodeURIComponent(input.sourceId)}`, {
        method: "PUT",
        body: jsonBody(input.fields),
      }),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: (sourceId: string) =>
      apiFetch(`/admin/sources/${encodeURIComponent(sourceId)}`, { method: "DELETE" }),
    onSuccess: invalidate,
  });
  const takedown = useMutation({
    mutationFn: (sourceId: string) =>
      apiFetch(`/admin/sources/${encodeURIComponent(sourceId)}/takedown`, {
        method: "POST",
      }),
    onSuccess: invalidate,
  });
  return { create, update, remove, takedown };
}

export interface DocumentFilters {
  source_id?: string;
  status?: string;
  limit?: number;
  offset?: number;
}

export function useDocuments(filters: DocumentFilters) {
  return useQuery({
    queryKey: ["admin", "documents", filters],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (filters.source_id) params.set("source_id", filters.source_id);
      if (filters.status) params.set("status", filters.status);
      if (filters.limit) params.set("limit", String(filters.limit));
      if (filters.offset) params.set("offset", String(filters.offset));
      const query = params.toString();
      const data = await apiFetch<{ documents: DocumentSummary[] }>(
        `/admin/documents${query ? `?${query}` : ""}`,
      );
      return data.documents;
    },
  });
}

export function useDocument(docId: string | null) {
  return useQuery({
    queryKey: ["admin", "document", docId],
    queryFn: async () => {
      const data = await apiFetch<{ document: DocumentDetail }>(
        `/admin/documents/${encodeURIComponent(docId!)}`,
      );
      return data.document;
    },
    enabled: Boolean(docId),
  });
}

export function useDocumentMutations() {
  const queryClient = useQueryClient();
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["admin", "documents"] });
  const rerun = useMutation({
    mutationFn: (docId: string) =>
      apiFetch(`/admin/documents/${encodeURIComponent(docId)}/rerun`, {
        method: "POST",
      }),
    onSuccess: async () => {
      await invalidate();
      await queryClient.invalidateQueries({ queryKey: ["admin", "document"] });
    },
  });
  const takedown = useMutation({
    mutationFn: (docId: string) =>
      apiFetch(`/admin/documents/${encodeURIComponent(docId)}/takedown`, {
        method: "POST",
      }),
    onSuccess: async () => {
      await invalidate();
      await queryClient.invalidateQueries({ queryKey: ["admin", "document"] });
    },
  });
  return { rerun, takedown };
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: {
      source_id: string;
      filename: string;
      content: string;
      mime_type?: string;
    }) =>
      apiFetch<{ upload: UploadResult }>("/admin/documents/upload", {
        method: "POST",
        body: jsonBody(input),
      }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["admin", "documents"] }),
  });
}

export function useFeedbackList(filters: { status?: string; rating?: string }) {
  return useQuery({
    queryKey: ["admin", "feedback", filters],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (filters.status) params.set("status", filters.status);
      if (filters.rating) params.set("rating", filters.rating);
      const query = params.toString();
      const data = await apiFetch<{ feedback: FeedbackRecord[] }>(
        `/admin/feedback${query ? `?${query}` : ""}`,
      );
      return data.feedback;
    },
  });
}

export function useFeedbackAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: {
      feedbackId: string;
      action: "assign" | "resolve" | "wontfix";
      body: Record<string, unknown>;
    }) =>
      apiFetch(
        `/admin/feedback/${encodeURIComponent(input.feedbackId)}/${input.action}`,
        { method: "POST", body: jsonBody(input.body) },
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["admin", "feedback"] }),
  });
}

export interface UsageFilters {
  from?: string;
  to?: string;
  group_by?: string;
  department?: string;
  scenario?: string;
}

export function useUsage(filters: UsageFilters) {
  return useQuery({
    queryKey: ["admin", "usage", filters],
    queryFn: () => {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(filters)) {
        if (value) params.set(key, value);
      }
      const query = params.toString();
      return apiFetch<UsageReport>(`/admin/usage${query ? `?${query}` : ""}`);
    },
  });
}

export function useMonitor(windowMinutes: number) {
  return useQuery({
    queryKey: ["admin", "monitor", windowMinutes],
    queryFn: () =>
      apiFetch<MonitorSnapshot>(
        `/admin/monitor?window_minutes=${windowMinutes}`,
      ),
    refetchInterval: 30_000,
  });
}
