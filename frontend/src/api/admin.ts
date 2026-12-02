import { apiGet, apiPost } from "./http";
import type { WebhookKey } from "./types";

export interface RotateKeyResult {
  keyId: string;
  secret: string;
  overlapUntil: string;
}

export function listWebhookKeys(): Promise<WebhookKey[]> {
  return apiGet<WebhookKey[]>("/api/v1/admin/webhook-keys");
}

export function rotateWebhookKey(): Promise<RotateKeyResult> {
  return apiPost<RotateKeyResult>("/api/v1/admin/webhook-keys/rotate");
}
