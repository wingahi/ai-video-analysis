<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { cancelTask, getTask, retryTask } from "../api/tasks";
import { deleteVideo } from "../api/videos";
import { ApiError } from "../api/http";
import type { TaskDetail } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import StatusTag from "../components/StatusTag.vue";
import { usePermission } from "../composables/usePermission";
import { useTaskPolling } from "../composables/useTaskPolling";
import { formatDateTime } from "../utils/format";
import { isTaskFinished } from "../utils/taskStatus";

const route = useRoute();
const router = useRouter();
const { can } = usePermission();

const taskId = computed(() => String(route.params.id ?? ""));
const task = ref<TaskDetail | null>(null);
const loading = ref(false);
const error = ref<ApiError | null>(null);
const cancelLoading = ref(false);
const retryLoading = ref(false);
const deleteLoading = ref(false);

const isFinished = computed(() => (task.value ? isTaskFinished(task.value.status) : false));
const canCancel = computed(
  () => can("task:cancel") && task.value !== null && !isFinished.value && !task.value.cancelRequested,
);
const canRetry = computed(() => can("task:retry") && task.value?.status === "FAILED");

function stageType(status: string): "success" | "danger" | "warning" | "info" {
  if (status === "SUCCESS") {
    return "success";
  }
  if (status === "FAILED") {
    return "danger";
  }
  if (status === "RUNNING") {
    return "warning";
  }
  return "info";
}

async function load(): Promise<void> {
  loading.value = true;
  try {
    task.value = await getTask(taskId.value);
    error.value = null;
    if (task.value && isTaskFinished(task.value.status)) {
      stop();
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
    throw err;
  } finally {
    loading.value = false;
  }
}

const { start, stop } = useTaskPolling(
  () => Boolean(task.value && !isTaskFinished(task.value.status)),
  load,
  { intervalMs: 2000 },
);

onMounted(async () => {
  try {
    await load();
  } catch {
    return;
  }
  if (task.value && !isTaskFinished(task.value.status)) {
    start();
  }
});

async function handleCancel(): Promise<void> {
  try {
    await ElMessageBox.confirm("确认取消该任务？已完成的阶段不会回滚。", "取消任务", {
      type: "warning",
      confirmButtonText: "取消任务",
      cancelButtonText: "返回",
    });
  } catch {
    return;
  }
  cancelLoading.value = true;
  try {
    task.value = await cancelTask(taskId.value);
    ElMessage.success("取消请求已提交");
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "取消失败");
  } finally {
    cancelLoading.value = false;
  }
}

async function handleRetry(): Promise<void> {
  retryLoading.value = true;
  try {
    task.value = await retryTask(taskId.value);
    ElMessage.success("任务已重新入队");
    error.value = null;
    start();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "重试失败");
  } finally {
    retryLoading.value = false;
  }
}

async function handleDeleteVideo(): Promise<void> {
  if (!task.value) {
    return;
  }
  const videoId = task.value.videoId;
  try {
    await ElMessageBox.prompt(
      `该操作会删除视频 ${videoId} 及全部关联任务、报告和证据，且不可恢复。请输入视频 ID 以确认：`,
      "删除视频及关联数据",
      {
        type: "error",
        confirmButtonText: "删除",
        cancelButtonText: "取消",
        inputPlaceholder: videoId,
        inputValidator: (value) => value === videoId || "输入与视频 ID 不一致",
      },
    );
  } catch {
    return;
  }
  deleteLoading.value = true;
  try {
    await deleteVideo(videoId);
    ElMessage.success("视频删除请求已提交");
    await router.replace({ name: "tasks" });
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "删除失败");
  } finally {
    deleteLoading.value = false;
  }
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>任务详情</h2>
        <div class="subtitle mono">{{ taskId }}</div>
      </div>
      <div class="toolbar">
        <el-button text type="primary" @click="router.push({ name: 'tasks' })">返回列表</el-button>
        <el-button v-if="task" :loading="loading" @click="load">刷新</el-button>
        <el-button
          v-if="task?.status === 'COMPLETED'"
          type="primary"
          @click="router.push({ name: 'task-report', params: { id: taskId } })"
        >
          查看报告
        </el-button>
        <el-button v-if="canCancel" :loading="cancelLoading" @click="handleCancel">取消任务</el-button>
        <el-button v-if="canRetry" type="warning" :loading="retryLoading" @click="handleRetry">
          重试任务
        </el-button>
        <el-button
          v-if="task && can('video:delete')"
          type="danger"
          plain
          :loading="deleteLoading"
          @click="handleDeleteVideo"
        >
          删除视频
        </el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="load" />

    <template v-if="task">
      <el-card shadow="never">
        <div class="progress-row">
          <StatusTag :status="task.status" :error-code="task.error?.code" />
          <span class="muted">当前阶段：{{ task.currentStage || "—" }}</span>
          <el-tag v-if="task.cancelRequested" type="warning" size="small">已请求取消</el-tag>
        </div>
        <el-progress :percentage="task.progress" :stroke-width="14" :text-inside="true" />
        <el-alert
          v-if="task.error"
          type="error"
          :closable="false"
          show-icon
          class="task-error"
          :title="`${task.error.code}: ${task.error.message}`"
        >
          可尝试重试任务；若错误指向源不可用或能力缺失，请先检查视频源与服务就绪状态。
        </el-alert>
      </el-card>

      <el-card shadow="never">
        <template #header>任务信息</template>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="任务 ID"><span class="mono">{{ task.taskId }}</span></el-descriptions-item>
          <el-descriptions-item label="视频 ID"><span class="mono">{{ task.videoId }}</span></el-descriptions-item>
          <el-descriptions-item label="档位">{{ task.profile }}</el-descriptions-item>
          <el-descriptions-item label="优先级">{{ task.priority }}</el-descriptions-item>
          <el-descriptions-item label="规则包">
            {{ task.rulePackId }}
            <span v-if="task.rulePackVersion" class="muted">@ {{ task.rulePackVersion }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(task.createdAt) }}</el-descriptions-item>
          <el-descriptions-item label="开始时间">{{ formatDateTime(task.startedAt) }}</el-descriptions-item>
          <el-descriptions-item label="结束时间">{{ formatDateTime(task.finishedAt) }}</el-descriptions-item>
        </el-descriptions>
      </el-card>

      <el-card shadow="never">
        <template #header>阶段执行</template>
        <el-table :data="task.stages" border size="small">
          <el-table-column prop="name" label="阶段" min-width="150" />
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-tag :type="stageType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="attempt" label="尝试" width="80" align="center" />
          <el-table-column label="开始时间" min-width="170">
            <template #default="{ row }">{{ formatDateTime(row.startedAt) }}</template>
          </el-table-column>
          <el-table-column label="结束时间" min-width="170">
            <template #default="{ row }">{{ formatDateTime(row.finishedAt) }}</template>
          </el-table-column>
          <el-table-column label="错误" min-width="200">
            <template #default="{ row }">
              <span v-if="row.errorCode" class="mono">{{ row.errorCode }}: {{ row.errorMessage }}</span>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无阶段记录" :image-size="70" />
          </template>
        </el-table>
      </el-card>
    </template>

    <el-skeleton v-else-if="loading" :rows="6" animated />
  </div>
</template>

<style scoped>
.progress-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 12px;
}

.task-error {
  margin-top: 14px;
}
</style>
