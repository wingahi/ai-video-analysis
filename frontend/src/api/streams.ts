import { apiGet, apiPost } from "./http";
import type { StreamSource } from "./types";

export interface StreamCreatePayload {
  url: string;
  profile: "fast" | "standard" | "deep";
  rulePackId?: string | null;
  segmentSeconds?: number | null;
}

export function listStreams(status?: string): Promise<{ items: StreamSource[] }> {
  return apiGet<{ items: StreamSource[] }>("/api/v1/streams", {
    params: { status: status || undefined },
  });
}

export function getStream(streamId: string): Promise<StreamSource> {
  return apiGet<StreamSource>(`/api/v1/streams/${encodeURIComponent(streamId)}`);
}

export function createStream(payload: StreamCreatePayload): Promise<StreamSource> {
  return apiPost<StreamSource>("/api/v1/streams", payload);
}

export function stopStream(streamId: string): Promise<StreamSource> {
  return apiPost<StreamSource>(`/api/v1/streams/${encodeURIComponent(streamId)}/stop`);
}
