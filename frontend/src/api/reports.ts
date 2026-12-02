import { apiGet, apiPost, apiText } from "./http";
import type { EvidenceUrlItem, ReportPayload } from "./types";

export interface EvidenceUrlsResult {
  items: EvidenceUrlItem[];
  expiresAt: string;
}

export function getReport(taskId: string): Promise<ReportPayload> {
  return apiGet<ReportPayload>(`/api/v1/tasks/${encodeURIComponent(taskId)}/report`, {
    params: { format: "json" },
  });
}

export function getReportHtml(taskId: string): Promise<string> {
  return apiText(`/api/v1/tasks/${encodeURIComponent(taskId)}/report`, {
    params: { format: "html" },
  });
}

export function refreshEvidenceUrls(
  taskId: string,
  objectKeys: string[],
): Promise<EvidenceUrlsResult> {
  return apiPost<EvidenceUrlsResult>("/api/v1/evidence/url", {
    taskId,
    objectKeys,
  });
}
