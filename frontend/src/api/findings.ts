import { apiGet, apiPatch } from "./http";
import type { Finding, PageResult } from "./types";

export interface FindingQuery {
  page?: number;
  size?: number;
  humanDecision?: string;
  severity?: string;
}

export function listFindings(taskId: string, query: FindingQuery = {}): Promise<PageResult<Finding>> {
  return apiGet<PageResult<Finding>>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/findings`,
    {
      params: {
        page: query.page ?? 1,
        size: query.size ?? 20,
        humanDecision: query.humanDecision || undefined,
        severity: query.severity || undefined,
      },
    },
  );
}

export function reviewFinding(
  taskId: string,
  findingId: string,
  decision: "CONFIRM" | "OVERTURN" | "UNCERTAIN",
  reason: string | null,
): Promise<Finding> {
  return apiPatch<Finding>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/findings/${encodeURIComponent(findingId)}`,
    { decision, reason },
  );
}

export const REVIEW_DECISION_LABELS: Record<string, string> = {
  CONFIRM: "确认违规",
  OVERTURN: "推翻结论",
  UNCERTAIN: "无法判定",
};
