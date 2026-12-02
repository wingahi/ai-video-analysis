<script setup lang="ts">
import { computed } from "vue";
import { ApiError } from "../api/http";

const props = defineProps<{
  error: ApiError | Error | string | null;
  retryable?: boolean;
}>();

const emit = defineEmits<{ (event: "retry"): void }>();

const title = computed(() => {
  if (typeof props.error === "string") {
    return props.error;
  }
  if (props.error instanceof ApiError) {
    return `${props.error.code} · ${props.error.message}`;
  }
  return props.error?.message ?? "未知错误";
});

const detail = computed(() => {
  if (props.error instanceof ApiError && props.error.requestId) {
    return `requestId: ${props.error.requestId}`;
  }
  return "";
});
</script>

<template>
  <el-alert type="error" :closable="false" show-icon class="error-alert">
    <template #title>
      <span class="error-title">{{ title }}</span>
    </template>
    <div v-if="detail" class="error-detail">{{ detail }}</div>
    <div v-if="props.retryable" class="error-actions">
      <el-button size="small" @click="emit('retry')">重试</el-button>
    </div>
  </el-alert>
</template>

<style scoped>
.error-alert {
  margin-bottom: 16px;
}
.error-title {
  word-break: break-all;
}
.error-detail {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  word-break: break-all;
}
.error-actions {
  margin-top: 8px;
}
</style>
