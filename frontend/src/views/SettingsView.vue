<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { listWebhookKeys, rotateWebhookKey, type RotateKeyResult } from "../api/admin";
import { ApiError } from "../api/http";
import type { WebhookKey } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { formatDateTime } from "../utils/format";

const keys = ref<WebhookKey[]>([]);
const loading = ref(false);
const rotating = ref(false);
const error = ref<ApiError | null>(null);

const secretVisible = ref(false);
const rotated = ref<RotateKeyResult | null>(null);

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    keys.value = await listWebhookKeys();
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
  } finally {
    loading.value = false;
  }
}

async function handleRotate(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "轮换后旧密钥进入重叠期，7 天内新旧密钥均可验签；新密钥仅展示一次，请立即保存。",
      "轮换 Webhook 密钥",
      { type: "warning", confirmButtonText: "轮换", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  rotating.value = true;
  try {
    rotated.value = await rotateWebhookKey();
    secretVisible.value = true;
    await load();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "轮换失败");
  } finally {
    rotating.value = false;
  }
}

async function copySecret(): Promise<void> {
  if (!rotated.value) {
    return;
  }
  try {
    await navigator.clipboard.writeText(rotated.value.secret);
    ElMessage.success("密钥已复制");
  } catch {
    ElMessage.warning("复制失败，请手动选择文本");
  }
}

onMounted(load);
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>系统设置</h2>
        <div class="subtitle">Webhook 密钥按租户管理，轮换时双密钥重叠 7 天</div>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-button type="primary" :loading="rotating" @click="handleRotate">轮换密钥</el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="load" />

    <el-card shadow="never">
      <template #header>Webhook 密钥</template>
      <el-table v-loading="loading" :data="keys" border stripe>
        <el-table-column prop="keyId" label="密钥 ID" min-width="220">
          <template #default="{ row }"><span class="mono">{{ row.keyId }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="重叠截止" min-width="180">
          <template #default="{ row }">{{ formatDateTime(row.overlapUntil) }}</template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="180">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="退役时间" min-width="180">
          <template #default="{ row }">{{ formatDateTime(row.retiredAt) }}</template>
        </el-table-column>
        <template #empty>
          <el-empty description="尚未创建 Webhook 密钥" :image-size="80">
            <el-button type="primary" :loading="rotating" @click="handleRotate">创建第一个密钥</el-button>
          </el-empty>
        </template>
      </el-table>
    </el-card>

    <el-dialog v-model="secretVisible" title="新密钥（仅展示一次）" width="560px" :close-on-click-modal="false">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="请立即将密钥写入调用方配置，关闭后无法再次查看"
        class="secret-alert"
      />
      <template v-if="rotated">
        <el-descriptions :column="1" border>
          <el-descriptions-item label="密钥 ID"><span class="mono">{{ rotated.keyId }}</span></el-descriptions-item>
          <el-descriptions-item label="密钥">
            <span class="mono secret-value">{{ rotated.secret }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="重叠截止">{{ formatDateTime(rotated.overlapUntil) }}</el-descriptions-item>
        </el-descriptions>
      </template>
      <template #footer>
        <el-button @click="copySecret">复制密钥</el-button>
        <el-button type="primary" @click="secretVisible = false">我已保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.secret-alert {
  margin-bottom: 16px;
}

.secret-value {
  word-break: break-all;
}
</style>
