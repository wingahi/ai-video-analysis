<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { exportTasks, listTasks } from "../api/tasks";
import { ApiError, saveBlob } from "../api/http";
import type { TaskSummary } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import StatusTag from "../components/StatusTag.vue";
import { usePermission } from "../composables/usePermission";
import { formatDateTime } from "../utils/format";
import { TASK_STATUS_LABELS } from "../utils/taskStatus";

const router = useRouter();
const { can } = usePermission();

const items = ref<TaskSummary[]>([]);
const total = ref(0);
const page = ref(1);
const size = ref(20);
const status = ref("");
const loading = ref(false);
const exporting = ref(false);
const error = ref<ApiError | null>(null);

const statusOptions = Object.entries(TASK_STATUS_LABELS).map(([value, label]) => ({
  value,
  label,
}));

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const result = await listTasks({ status: status.value || undefined, page: page.value, size: size.value });
    items.value = result.items;
    total.value = result.total;
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
  } finally {
    loading.value = false;
  }
}

function applyStatus(): void {
  page.value = 1;
  void load();
}

function handlePageChange(next: number): void {
  page.value = next;
  void load();
}

function handleSizeChange(next: number): void {
  size.value = next;
  page.value = 1;
  void load();
}

async function handleExport(): Promise<void> {
  exporting.value = true;
  try {
    const result = await exportTasks(status.value || undefined);
    saveBlob(result.blob, result.filename ?? "tasks.jsonl");
    ElMessage.success("导出文件已开始下载");
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "导出失败");
  } finally {
    exporting.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>任务列表</h2>
        <div class="subtitle">按状态筛选、查看进度并导出 JSONL</div>
      </div>
      <div class="toolbar">
        <el-select v-model="status" placeholder="全部状态" clearable style="width: 150px" @change="applyStatus">
          <el-option v-for="option in statusOptions" :key="option.value" :label="option.label" :value="option.value" />
        </el-select>
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-button v-if="can('task:export')" :loading="exporting" @click="handleExport">导出 JSONL</el-button>
        <el-button v-if="can('task:create')" type="primary" @click="router.push({ name: 'task-create' })">
          新建任务
        </el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="load" />

    <el-card shadow="never">
      <el-table v-loading="loading" :data="items" border stripe>
        <el-table-column prop="taskId" label="任务 ID" min-width="220">
          <template #default="{ row }">
            <el-link type="primary" :underline="false" @click="router.push({ name: 'task-detail', params: { id: row.taskId } })">
              <span class="mono">{{ row.taskId }}</span>
            </el-link>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="150">
          <template #default="{ row }">
            <StatusTag :status="row.status" :error-code="row.errorCode" />
          </template>
        </el-table-column>
        <el-table-column label="进度" width="140">
          <template #default="{ row }">
            <el-progress :percentage="row.progress" :stroke-width="8" />
          </template>
        </el-table-column>
        <el-table-column prop="profile" label="档位" width="100" />
        <el-table-column prop="priority" label="优先级" width="100" />
        <el-table-column prop="currentStage" label="当前阶段" width="130">
          <template #default="{ row }">{{ row.currentStage || "—" }}</template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="结束时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.finishedAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="router.push({ name: 'task-detail', params: { id: row.taskId } })">
              详情
            </el-button>
            <el-button
              v-if="row.status === 'COMPLETED'"
              size="small"
              text
              type="primary"
              @click="router.push({ name: 'task-report', params: { id: row.taskId } })"
            >
              报告
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="当前筛选条件下没有任务">
            <el-button v-if="can('task:create')" type="primary" @click="router.push({ name: 'task-create' })">
              创建第一个任务
            </el-button>
          </el-empty>
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          :current-page="page"
          :page-size="size"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="handlePageChange"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
