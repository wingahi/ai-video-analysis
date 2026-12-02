import { onBeforeUnmount, ref } from "vue";

export interface PollingOptions {
  intervalMs?: number;
  maxIntervalMs?: number;
}

/**
 * 按固定间隔轮询，失败时指数退避；active() 返回 false 时停止。
 */
export function useTaskPolling(
  active: () => boolean,
  load: () => Promise<void>,
  options: PollingOptions = {},
) {
  const interval = options.intervalMs ?? 2000;
  const maxInterval = options.maxIntervalMs ?? 30000;
  const polling = ref(false);

  let timer: number | null = null;
  let failures = 0;
  let disposed = false;

  function clearTimer(): void {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
  }

  function schedule(delay: number): void {
    clearTimer();
    if (disposed) {
      return;
    }
    timer = window.setTimeout(tick, delay);
  }

  async function tick(): Promise<void> {
    if (disposed) {
      return;
    }
    try {
      await load();
      failures = 0;
    } catch {
      failures += 1;
    }
    if (disposed || !active()) {
      polling.value = false;
      return;
    }
    schedule(Math.min(interval * 2 ** failures, maxInterval));
  }

  function start(): void {
    if (disposed || polling.value) {
      return;
    }
    polling.value = true;
    failures = 0;
    schedule(0);
  }

  function stop(): void {
    polling.value = false;
    clearTimer();
  }

  onBeforeUnmount(() => {
    disposed = true;
    clearTimer();
  });

  return { polling, start, stop };
}
