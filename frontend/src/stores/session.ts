import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { fetchMe } from "../api/auth";
import { SESSION_KEY, TOKEN_KEY } from "../api/http";
import type { Me } from "../api/types";

function readStoredMe(): Me | null {
  const raw = sessionStorage.getItem(SESSION_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as Me;
    if (!parsed || typeof parsed.tenantId !== "string" || !Array.isArray(parsed.scopes)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export const useSessionStore = defineStore("session", () => {
  const token = ref<string | null>(sessionStorage.getItem(TOKEN_KEY));
  const me = ref<Me | null>(readStoredMe());
  const loading = ref(false);

  const scopes = computed(() => me.value?.scopes ?? []);
  const tenantId = computed(() => me.value?.tenantId ?? "");
  const tokenId = computed(() => me.value?.tokenId ?? "");
  const isAuthenticated = computed(() => Boolean(token.value));

  function persist(next: Me): void {
    me.value = next;
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(next));
  }

  function logout(): void {
    token.value = null;
    me.value = null;
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(SESSION_KEY);
  }

  async function login(raw: string): Promise<void> {
    const value = raw.trim();
    if (!value) {
      throw new Error("Token 不能为空");
    }
    sessionStorage.setItem(TOKEN_KEY, value);
    token.value = value;
    loading.value = true;
    try {
      persist(await fetchMe());
    } catch (error) {
      logout();
      throw error;
    } finally {
      loading.value = false;
    }
  }

  async function restore(): Promise<void> {
    if (!token.value) {
      return;
    }
    loading.value = true;
    try {
      persist(await fetchMe());
    } finally {
      loading.value = false;
    }
  }

  function hasScope(scope: string): boolean {
    return scopes.value.includes("admin") || scopes.value.includes(scope);
  }

  return {
    token,
    me,
    loading,
    scopes,
    tenantId,
    tokenId,
    isAuthenticated,
    login,
    restore,
    logout,
    hasScope,
  };
});
