export const TASK_STATUS_LABELS: Record<string, string> = {
  CREATED: "已创建",
  QUEUED: "排队中",
  INGESTING: "接入中",
  PREPROCESSING: "预处理",
  TRANSCRIBING: "转写中",
  PERCEIVING: "感知中",
  RETRIEVING_RULES: "检索规则",
  JUDGING: "判定中",
  AGGREGATING: "聚合中",
  COMPLETED: "已完成",
  FAILED: "失败",
  CANCELLED: "已取消",
};

export type TagType = "primary" | "success" | "warning" | "danger" | "info";

export function taskStatusLabel(status: string): string {
  return TASK_STATUS_LABELS[status] ?? status;
}

export function taskStatusType(status: string): TagType {
  if (status === "COMPLETED") {
    return "success";
  }
  if (status === "FAILED") {
    return "danger";
  }
  if (status === "CANCELLED" || status === "CREATED" || status === "QUEUED") {
    return "info";
  }
  return "warning";
}

export function isTaskFinished(status: string): boolean {
  return status === "COMPLETED" || status === "FAILED" || status === "CANCELLED";
}

export const DECISION_LABELS: Record<string, string> = {
  REJECT: "建议驳回",
  REVIEW: "建议复核",
  PASS: "通过",
};

export function severityType(severity: string): TagType {
  if (severity === "HIGH") {
    return "danger";
  }
  if (severity === "MEDIUM") {
    return "warning";
  }
  return "info";
}

export const HUMAN_DECISION_LABELS: Record<string, string> = {
  CONFIRMED: "已确认",
  OVERTURNED: "已推翻",
  UNCERTAIN: "无法判定",
};

export function streamStatusType(status: string): TagType {
  if (status === "ACTIVE") {
    return "success";
  }
  if (status === "ERROR") {
    return "danger";
  }
  return "info";
}
