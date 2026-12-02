import axios, { AxiosError, type AxiosRequestConfig } from "axios";
import type { ApiErrorBody, Envelope } from "./types";
import { randomId } from "../utils/id";

export const TOKEN_KEY = "aiva.token";
export const SESSION_KEY = "aiva.session";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string;
  readonly details?: unknown;

  constructor(status: number, code: string, message: string, requestId = "", details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

let redirecting = false;

function handleUnauthorized(): void {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(SESSION_KEY);
  if (redirecting || window.location.pathname.startsWith(`${import.meta.env.BASE_URL}login`)) {
    return;
  }
  redirecting = true;
  const base = import.meta.env.BASE_URL;
  const redirect = window.location.pathname + window.location.search;
  window.location.replace(`${base}login?expired=1&redirect=${encodeURIComponent(redirect)}`);
}

function parseBody(raw: unknown): ApiErrorBody | null {
  if (!raw) {
    return null;
  }
  if (typeof raw === "string") {
    try {
      return JSON.parse(raw) as ApiErrorBody;
    } catch {
      return null;
    }
  }
  return typeof raw === "object" ? (raw as ApiErrorBody) : null;
}

const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "",
  timeout: 60000,
});

http.interceptors.request.use((config) => {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  config.headers["X-Request-Id"] = randomId("req");
  return config;
});

http.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    const status = error.response?.status ?? 0;
    const body = parseBody(error.response?.data);
    if (status === 401) {
      handleUnauthorized();
    }
    throw new ApiError(
      status,
      body?.error?.code ?? (status ? `HTTP_${status}` : "NETWORK_ERROR"),
      body?.error?.message ?? (status ? `请求失败（HTTP ${status}）` : "网络连接失败，请检查后端服务"),
      body?.requestId ?? "",
      body?.error?.details,
    );
  },
);

export async function apiGet<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
  const response = await http.get<Envelope<T>>(url, config);
  return response.data.data;
}

export async function apiPost<T>(
  url: string,
  payload?: unknown,
  config?: AxiosRequestConfig,
): Promise<T> {
  const response = await http.post<Envelope<T>>(url, payload, config);
  return response.data.data;
}

export async function apiPatch<T>(
  url: string,
  payload?: unknown,
  config?: AxiosRequestConfig,
): Promise<T> {
  const response = await http.patch<Envelope<T>>(url, payload, config);
  return response.data.data;
}

export async function apiDelete<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
  const response = await http.delete<Envelope<T>>(url, config);
  return response.data.data;
}

export interface DownloadResult {
  blob: Blob;
  filename: string | null;
}

function filenameFromDisposition(value: string | undefined): string | null {
  if (!value) {
    return null;
  }
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(value);
  return match ? decodeURIComponent(match[1]) : null;
}

export async function apiDownload(url: string, config?: AxiosRequestConfig): Promise<DownloadResult> {
  const response = await http.get<Blob>(url, { ...config, responseType: "blob" });
  return {
    blob: response.data,
    filename: filenameFromDisposition(response.headers["content-disposition"]),
  };
}

export async function apiText(url: string, config?: AxiosRequestConfig): Promise<string> {
  const response = await http.get<string>(url, {
    ...config,
    responseType: "text",
    transformResponse: [(data: unknown) => data],
  });
  return response.data;
}

export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function openBlob(blob: Blob): void {
  const url = URL.createObjectURL(blob);
  window.open(url, "_blank", "noopener");
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}
