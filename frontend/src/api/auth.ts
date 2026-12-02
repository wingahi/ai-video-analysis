import { apiGet } from "./http";
import type { Me } from "./types";

export function fetchMe(): Promise<Me> {
  return apiGet<Me>("/api/v1/me");
}
