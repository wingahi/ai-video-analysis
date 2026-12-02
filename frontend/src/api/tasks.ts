import { apiDownload, apiGet, apiPost, type DownloadResult } from "./http";
import type { PageResult, TaskCreatePayload, TaskDetail, TaskSummary } from "./types";

export interface TaskListQuery {
  status?: string;
  page?: number;
  size?: number;
}

export function listTasks(query: TaskListQuery = {}): Promise<PageResult<TaskSummary>> {
  return apiGet<PageResult<TaskSummary>>("/api/v1/tasks", {
    params: {
      status: query.status || undefined,
      page: query.page ?? 1,
      size: query.size ?? 20,
    },
  });
}

export function getTask(taskId: string): Promise<TaskDetail> {
  return apiGet<TaskDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}`);
}

export function createTaskJson(
  payload: TaskCreatePayload,
  idempotencyKey: string,
): Promise<TaskDetail> {
  return apiPost<TaskDetail>("/api/v1/tasks", payload, {
    headers: { "Idempotency-Key": idempotencyKey },
  });
}

export function createTaskUpload(
  form: FormData,
  idempotencyKey: string,
): Promise<TaskDetail> {
  return apiPost<TaskDetail>("/api/v1/tasks", form, {
    headers: { "Idempotency-Key": idempotencyKey },
    timeout: 300000,
  });
}

export function cancelTask(taskId: string): Promise<TaskDetail> {
  return apiPost<TaskDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`);
}

export function retryTask(taskId: string): Promise<TaskDetail> {
  return apiPost<TaskDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}/retry`);
}

export function exportTasks(status?: string): Promise<DownloadResult> {
  return apiDownload("/api/v1/tasks/export", {
    params: { status: status || undefined },
  });
}
