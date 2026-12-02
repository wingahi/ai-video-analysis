import { apiDelete, apiGet, apiPost } from "./http";
import type { CalibrationRun, PageResult, SampleInput, ScoringSample } from "./types";

export function listSamples(
  page = 1,
  size = 20,
  taskId?: string,
): Promise<PageResult<ScoringSample>> {
  return apiGet<PageResult<ScoringSample>>("/api/v1/scoring/samples", {
    params: { page, size, taskId: taskId || undefined },
  });
}

export function createSample(payload: SampleInput): Promise<ScoringSample & { created: boolean }> {
  return apiPost<ScoringSample & { created: boolean }>("/api/v1/scoring/samples", payload);
}

export interface SampleImportResult {
  created: number;
  updated: number;
  errors: { index: number; taskId: string; code: string; message: string }[];
}

export function importSamples(samples: SampleInput[]): Promise<SampleImportResult> {
  return apiPost<SampleImportResult>("/api/v1/scoring/samples/batch", { samples });
}

export function deleteSample(sampleId: string): Promise<{ deleted: boolean }> {
  return apiDelete<{ deleted: boolean }>(`/api/v1/scoring/samples/${encodeURIComponent(sampleId)}`);
}

export function listCalibrations(page = 1, size = 20): Promise<PageResult<CalibrationRun>> {
  return apiGet<PageResult<CalibrationRun>>("/api/v1/scoring/calibrations", {
    params: { page, size },
  });
}

export function getActiveCalibration(): Promise<CalibrationRun | null> {
  return apiGet<CalibrationRun | null>("/api/v1/scoring/calibrations/active");
}

export function createCalibration(): Promise<CalibrationRun> {
  return apiPost<CalibrationRun>("/api/v1/scoring/calibrations");
}

export function activateCalibration(calibrationId: string): Promise<CalibrationRun> {
  return apiPost<CalibrationRun>(
    `/api/v1/scoring/calibrations/${encodeURIComponent(calibrationId)}/activate`,
  );
}

export function deactivateCalibration(): Promise<{ deactivated: number }> {
  return apiPost<{ deactivated: number }>("/api/v1/scoring/calibrations/deactivate");
}
