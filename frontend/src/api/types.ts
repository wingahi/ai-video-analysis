export interface Envelope<T> {
  requestId: string;
  data: T;
}

export interface ApiErrorBody {
  requestId?: string;
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
}

export interface Me {
  tenantId: string;
  tokenId: string;
  scopes: string[];
}

export interface TaskStage {
  name: string;
  status: string;
  attempt: number;
  startedAt: string | null;
  finishedAt: string | null;
  errorCode: string | null;
  errorMessage: string | null;
}

export interface TaskSummary {
  taskId: string;
  videoId: string;
  status: string;
  progress: number;
  profile: string;
  priority: string;
  currentStage: string | null;
  errorCode: string | null;
  createdAt: string | null;
  finishedAt: string | null;
}

export interface TaskDetail {
  taskId: string;
  videoId: string;
  status: string;
  progress: number;
  profile: string;
  priority: string;
  rulePackId: string;
  rulePackVersion: string | null;
  currentStage: string | null;
  cancelRequested: boolean;
  error: { code: string; message: string } | null;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  stages: TaskStage[];
}

export interface TaskCreatePayload {
  source: { type: "url" | "object_key"; url?: string; objectKey?: string };
  profile: "fast" | "standard" | "deep";
  rulePackId?: string | null;
  priority: "low" | "normal" | "high";
  language: "zh-CN";
  callbackUrl?: string | null;
}

export interface EvidenceRef {
  keyframes?: string[];
  transcript?: string;
  ocrText?: string;
  segmentRef?: string;
  tsMs?: number;
}

export interface RuleRef {
  ruleId?: string;
  title?: string;
  severity?: string;
  quote?: string;
}

export interface ReportViolation {
  findingId: string;
  personId: string | null;
  category: string;
  subCategory: string | null;
  severity: string;
  confidence: number;
  agreement: number | null;
  startMs: number;
  endMs: number;
  evidence: EvidenceRef;
  ruleRefs: RuleRef[];
  explanation: string;
}

export interface ReportPerson {
  personId: string;
  startMs: number;
  endMs: number;
  screenTimeMs: number;
  screenTimeRatio: number;
  faceVisibilityRatio: number;
  confidence: number;
}

export interface ReportSpeaker {
  speakerId: string;
  speakingMs: number;
  speakingRatio: number;
  turnCount: number;
}

export interface ReportPayload {
  schemaVersion: string;
  taskId: string;
  video: {
    videoId: string;
    durationMs: number | null;
    width: number | null;
    height: number | null;
    fps: number | null;
    codec: string | null;
    hasAudio: boolean | null;
    language: string | null;
  };
  rulePack: {
    rulePackId: string;
    name: string | null;
    version: string | null;
    citationMode: string;
  };
  decision: {
    result: string;
    riskLevel: string;
    confidence: number | null;
    agreement: number | null;
    summary: string;
  };
  violations: ReportViolation[];
  persons: ReportPerson[];
  speakers: ReportSpeaker[];
  quality: {
    score: number | null;
    grade: string | null;
    dimensions: Record<string, number>;
    confidence: number;
    topDeductions: unknown[];
    scoringMode: string;
    calibrationId: string | null;
  };
  processing: {
    profile: string;
    ruleCitations: number;
    tokens: { in: number | null; out: number | null };
    estimatedCost: number;
    promptVersion: string | null;
    windowModel: string | null;
    templateVersion: string | null;
    scoringMode: string;
    calibrationId: string | null;
    generatedAt: string;
  };
  disclaimer: string;
}

export interface Finding {
  taskId: string;
  findingId: string;
  personId: string | null;
  category: string;
  subCategory: string | null;
  severity: string;
  confidence: number;
  agreement: number | null;
  startMs: number;
  endMs: number;
  explanation: string;
  ruleRefs: RuleRef[];
  humanDecision: string | null;
  humanReason: string | null;
  reviewedAt: string | null;
}

export interface EvidenceUrlItem {
  key: string;
  url: string;
  expiresAt: string;
}

export interface StreamSegment {
  segmentId: string;
  seq: number;
  objectKey: string | null;
  taskId: string | null;
  status: string;
  startedAt: string | null;
  finishedAt: string | null;
  error: string | null;
}

export interface StreamSource {
  streamId: string;
  url: string;
  profile: string;
  rulePackId: string | null;
  segmentSeconds: number;
  status: string;
  consecutiveFailures: number;
  lastError: string | null;
  createdAt: string | null;
  stoppedAt: string | null;
  segments: StreamSegment[];
}

export interface WebhookKey {
  keyId: string;
  status: string;
  overlapUntil: string | null;
  createdAt: string | null;
  retiredAt: string | null;
}

export interface ScoringSample {
  sampleId: string;
  taskId: string;
  evaluator: string;
  overallScore: number;
  grade: string | null;
  dimensions: Record<string, number>;
  notes: string | null;
  source: string;
  createdAt: string | null;
}

export interface SampleInput {
  taskId: string;
  evaluator: string;
  overallScore: number;
  grade?: string | null;
  dimensions?: Record<string, number>;
  notes?: string | null;
}

export interface CalibrationRun {
  calibrationId: string;
  status: string;
  sampleCount: number;
  metrics: Record<string, unknown>;
  config: {
    weights?: Record<string, number>;
    thresholds?: Record<string, number>;
    intercept?: number;
    method?: string;
  };
  createdBy: string;
  createdAt: string | null;
  activatedAt: string | null;
}

export interface EvalDataset {
  datasetId: string;
  name: string;
  description: string | null;
  rulePackId: string | null;
  status: string;
  sampleCount?: number;
  createdBy: string;
  createdAt: string | null;
}

export interface EvalLabel {
  category: string;
  subCategory?: string | null;
  severity?: string;
  startMs: number;
  endMs: number;
}

export interface EvalSample {
  sampleId: string;
  datasetId: string;
  taskId: string;
  labeler: string;
  split: string;
  violations: EvalLabel[];
  notes: string | null;
  createdAt: string | null;
}

export interface EvalSampleInput {
  taskId: string;
  labeler: string;
  split?: string;
  violations: EvalLabel[];
  notes?: string | null;
}

export interface EvalRun {
  runId: string;
  datasetId: string;
  status: string;
  sampleCount: number;
  metrics: {
    precision?: number;
    recall?: number;
    f1?: number;
    tp?: number;
    fp?: number;
    fn?: number;
    severityAccuracy?: number;
    evaluatedSamples?: number;
    perCategory?: Record<string, Record<string, number>>;
    errors?: { taskId: string; reason: string }[];
  };
  config: Record<string, unknown>;
  reportKey: string | null;
  error: string | null;
  createdBy: string;
  startedAt: string | null;
  finishedAt: string | null;
  createdAt: string | null;
}
