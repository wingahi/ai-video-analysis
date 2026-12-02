<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { createStream, getStream, listStreams, stopStream } from "../api/streams";
import { ApiError } from "../api/http";
import type { StreamSource } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { DEFAULT_JUDGING_PROFILE_ID, JUDGING_PROFILES } from "../constants/judgingProfiles";
import { usePermission } from "../composables/usePermission";
import { formatDateTime } from "../utils/format";
import { streamStatusType } from "../utils/taskStatus";

const router = useRouter();
const { can } = usePermission();

const streams = ref<StreamSource[]>([]);
const loading = ref(false);
const error = ref<ApiError | null>(null);
const statusFilter = ref("");

const judgingProfiles = JUDGING_PROFILES;

const createVisible = ref(false);
const submitting = ref(false);
const createError = ref<ApiError | Error | null>(null);
const form = reactive({
  url: "",
  profile: "standard" as "fast" | "standard" | "deep",
  segmentSeconds: 30,
  rulePackId: "",
});

const detailVisible = ref(false);
const detailLoading = ref(false);
const detailError = ref<ApiError | null>(null);
const detail = ref<StreamSource | null>(null);
const stoppingId = ref("");

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const result = await listStreams(statusFilter.value || undefined);
    streams.value = result.items;
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
  } finally {
    loading.value = false;
  }
}

function openCreate(): void {
  form.url = "";
  form.profile = "standard";
  form.segmentSeconds = 30;
  form.rulePackId = DEFAULT_JUDGING_PROFILE_ID;
  createError.value = null;
  createVisible.value = true;
}

async function submitCreate(): Promise<void> {
  const url = form.url.trim();
  if (!/^(rtsp|https?):\/\//i.test(url)) {
    createError.value = new Error("地址必须以 rtsp://、http:// 或 https:// 开头");
    return;
  }
  if (form.segmentSeconds < 5 || form.segmentSeconds > 300) {
    createError.value = new Error("切片长度需在 5–300 秒之间");
    return;
  }
  submitting.value = true;
  createError.value = null;
  try {
    await createStream({
      url,
      profile: form.profile,
      segmentSeconds: form.segmentSeconds,
      rulePackId: form.rulePackId || null,
    });
    ElMessage.success("直播源已创建，调度器将开始切片");
    createVisible.value = false;
    await load();
  } catch (err) {
    createError.value = err instanceof ApiError ? err : new Error("创建失败");
  } finally {
    submitting.value = false;
  }
}

async function handleStop(stream: StreamSource): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认停止直播源 ${stream.streamId}？已生成的任务不受影响。`, "停止直播源", {
      type: "warning",
      confirmButtonText: "停止",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  stoppingId.value = stream.streamId;
  try {
    await stopStream(stream.streamId);
    ElMessage.success("直播源已停止");
    await load();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "停止失败");
  } finally {
    stoppingId.value = "";
  }
}

async function openDetail(stream: StreamSource): Promise<void> {
  detailVisible.value = true;
  detail.value = null;
  detailError.value = null;
  detailLoading.value = true;
  try {
    detail.value = await getStream(stream.streamId);
  } catch (err) {
    detailError.value = err instanceof ApiError ? err : null;
  } finally {
    detailLoading.value = false;
  }
}

onMounted(async () => {
  await load();
});
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>直播管理</h2>
        <div class="subtitle">RTSP / HTTP 拉流切片后复用分析管线，默认切片 30 秒</div>
      </div>
      <div class="toolbar">
        <el-select v-model="statusFilter" placeholder="全部状态" clearable style="width: 140px" @change="load">
          <el-option label="运行中" value="ACTIVE" />
          <el-option label="异常" value="ERROR" />
          <el-option label="已停止" value="STOPPED" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-button v-if="can('stream:manage')" type="primary" @click="openCreate">新建直播源</el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="load" />

    <el-card shadow="never">
      <el-table v-loading="loading" :data="streams" border stripe>
        <el-table-column prop="streamId" label="直播源" min-width="200">
          <template #default="{ row }">
            <span class="mono">{{ row.streamId }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="url" label="地址" min-width="240" show-overflow-tooltip />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="streamStatusType(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="profile" label="档位" width="100" />
        <el-table-column prop="segmentSeconds" label="切片(秒)" width="100" align="center" />
        <el-table-column prop="consecutiveFailures" label="连续失败" width="100" align="center" />
        <el-table-column label="最近错误" min-width="200">
          <template #default="{ row }">
            <span v-if="row.lastError" class="error-text">{{ row.lastError }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="170" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="openDetail(row)">切片</el-button>
            <el-button
              v-if="can('stream:manage') && row.status !== 'STOPPED'"
              size="small"
              text
              type="danger"
              :loading="stoppingId === row.streamId"
              @click="handleStop(row)"
            >
              停止
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无直播源">
            <el-button v-if="can('stream:manage')" type="primary" @click="openCreate">创建直播源</el-button>
          </el-empty>
        </template>
      </el-table>
    </el-card>

    <el-dialog v-model="createVisible" title="新建直播源" width="560px">
      <ErrorAlert v-if="createError" :error="createError" />
      <el-form label-position="top">
        <el-form-item label="拉流地址">
          <el-input v-model="form.url" placeholder="rtsp://host/path 或 https://host/live.m3u8" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="分析档位">
              <el-select v-model="form.profile" style="width: 100%">
                <el-option label="fast" value="fast" />
                <el-option label="standard" value="standard" />
                <el-option label="deep" value="deep" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="切片长度（秒）">
              <el-input-number v-model="form.segmentSeconds" :min="5" :max="300" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="判定门禁">
          <el-select v-model="form.rulePackId" style="width: 100%">
            <el-option
              v-for="profile in judgingProfiles"
              :key="profile.id"
              :label="`${profile.name}（${profile.id}）`"
              :value="profile.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" title="直播切片" size="70%">
      <div v-if="detailLoading" v-loading="true" style="height: 200px" />
      <ErrorAlert v-else-if="detailError" :error="detailError" retryable @retry="detail && openDetail(detail)" />
      <template v-else-if="detail">
        <el-descriptions :column="2" border class="detail-meta">
          <el-descriptions-item label="直播源"><span class="mono">{{ detail.streamId }}</span></el-descriptions-item>
          <el-descriptions-item label="状态">{{ detail.status }}</el-descriptions-item>
          <el-descriptions-item label="地址" :span="2">{{ detail.url }}</el-descriptions-item>
          <el-descriptions-item label="切片长度">{{ detail.segmentSeconds }} 秒</el-descriptions-item>
          <el-descriptions-item label="连续失败">{{ detail.consecutiveFailures }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(detail.createdAt) }}</el-descriptions-item>
          <el-descriptions-item label="停止时间">{{ formatDateTime(detail.stoppedAt) }}</el-descriptions-item>
          <el-descriptions-item v-if="detail.lastError" label="最近错误" :span="2">
            {{ detail.lastError }}
          </el-descriptions-item>
        </el-descriptions>

        <el-table :data="detail.segments" border size="small">
          <el-table-column prop="seq" label="序号" width="80" />
          <el-table-column label="任务" min-width="200">
            <template #default="{ row }">
              <el-link
                v-if="row.taskId"
                type="primary"
                :underline="false"
                @click="router.push({ name: 'task-detail', params: { id: row.taskId } })"
              >
                <span class="mono">{{ row.taskId }}</span>
              </el-link>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="110" />
          <el-table-column label="开始时间" min-width="170">
            <template #default="{ row }">{{ formatDateTime(row.startedAt) }}</template>
          </el-table-column>
          <el-table-column label="结束时间" min-width="170">
            <template #default="{ row }">{{ formatDateTime(row.finishedAt) }}</template>
          </el-table-column>
          <el-table-column label="错误" min-width="180">
            <template #default="{ row }">
              <span v-if="row.error" class="error-text">{{ row.error }}</span>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无切片记录" :image-size="70" />
          </template>
        </el-table>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.error-text {
  color: var(--el-color-danger);
  font-size: 12px;
  word-break: break-all;
}

.detail-meta {
  margin-bottom: 16px;
}
</style>
