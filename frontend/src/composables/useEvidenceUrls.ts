import { onBeforeUnmount, ref } from "vue";
import { ApiError } from "../api/http";
import { refreshEvidenceUrls } from "../api/reports";

export function useEvidenceUrls(taskId: string) {
  const urls = ref<Record<string, string>>({});
  const loading = ref(false);
  const error = ref<ApiError | null>(null);
  const expiresAt = ref(0);

  let keys: string[] = [];
  let timer: number | null = null;

  function clearTimer(): void {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
  }

  function schedule(): void {
    clearTimer();
    if (!expiresAt.value) {
      return;
    }
    const delay = Math.max(expiresAt.value - Date.now() - 60000, 5000);
    timer = window.setTimeout(() => {
      if (keys.length) {
        void load(keys);
      }
    }, delay);
  }

  async function load(objectKeys: string[]): Promise<void> {
    const unique = Array.from(new Set(objectKeys.filter((item) => Boolean(item))));
    if (unique.length === 0) {
      urls.value = {};
      keys = [];
      return;
    }
    keys = unique;
    loading.value = true;
    try {
      const result = await refreshEvidenceUrls(taskId, unique);
      const mapping: Record<string, string> = {};
      for (const item of result.items) {
        mapping[item.key] = item.url;
      }
      urls.value = mapping;
      expiresAt.value = Date.parse(result.expiresAt);
      error.value = null;
      schedule();
    } catch (err) {
      error.value = err instanceof ApiError ? err : null;
    } finally {
      loading.value = false;
    }
  }

  function reset(): void {
    clearTimer();
    urls.value = {};
    keys = [];
    expiresAt.value = 0;
    error.value = null;
  }

  onBeforeUnmount(clearTimer);

  return { urls, loading, error, expiresAt, load, reset };
}
