import { apiDelete, apiDownload, apiGet, apiPost, type DownloadResult } from "./http";
import type {
  EvalDataset,
  EvalRun,
  EvalSample,
  EvalSampleInput,
  PageResult,
} from "./types";

export function listDatasets(): Promise<{ items: EvalDataset[] }> {
  return apiGet<{ items: EvalDataset[] }>("/api/v1/eval/datasets");
}

export interface DatasetInput {
  name: string;
  description?: string | null;
  rulePackId?: string | null;
}

export function createDataset(payload: DatasetInput): Promise<EvalDataset> {
  return apiPost<EvalDataset>("/api/v1/eval/datasets", payload);
}

export function listEvalSamples(
  datasetId: string,
  page = 1,
  size = 20,
): Promise<PageResult<EvalSample>> {
  return apiGet<PageResult<EvalSample>>(
    `/api/v1/eval/datasets/${encodeURIComponent(datasetId)}/samples`,
    { params: { page, size } },
  );
}

export interface EvalSampleImportResult {
  created: number;
  updated: number;
  errors: { index: number; taskId: string; code: string; message: string }[];
}

export function importEvalSamples(
  datasetId: string,
  samples: EvalSampleInput[],
): Promise<EvalSampleImportResult> {
  return apiPost<EvalSampleImportResult>(
    `/api/v1/eval/datasets/${encodeURIComponent(datasetId)}/samples/batch`,
    { samples },
  );
}

export function deleteEvalSample(datasetId: string, sampleId: string): Promise<{ deleted: boolean }> {
  return apiDelete<{ deleted: boolean }>(
    `/api/v1/eval/datasets/${encodeURIComponent(datasetId)}/samples/${encodeURIComponent(sampleId)}`,
  );
}

export function runEvaluation(datasetId: string): Promise<EvalRun> {
  return apiPost<EvalRun>(`/api/v1/eval/datasets/${encodeURIComponent(datasetId)}/runs`);
}

export function listRuns(
  datasetId?: string,
  page = 1,
  size = 20,
): Promise<PageResult<EvalRun>> {
  return apiGet<PageResult<EvalRun>>("/api/v1/eval/runs", {
    params: { datasetId: datasetId || undefined, page, size },
  });
}

export function downloadRunReport(runId: string): Promise<DownloadResult> {
  return apiDownload(`/api/v1/eval/runs/${encodeURIComponent(runId)}/report`);
}
