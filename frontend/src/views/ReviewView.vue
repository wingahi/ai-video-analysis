<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { listTasks } from "../api/tasks";
import { listFindings, REVIEW_DECISION_LABELS, reviewFinding } from "../api/findings";
import { ApiError } from "../api/http";
import type { Finding, TaskSummary } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { usePermission } from "../composables/usePermission";
import { formatDateTime, formatMs, formatScore } from "../utils/format";
import { HUMAN_DECISION_LABELS, severityType } from "../utils/taskStatus";

const route = useRoute();
const router = useRouter();
const { can } = usePermission();

const tasks = ref<TaskSummary[]>([]);
const tasksLoading = ref(false);
const tasksError = ref<ApiError | null>(null);

const selectedTaskId = ref<string>(
  typeof route.query.taskId === "string" ? route.query.taskId : "",
);
const humanDecision = ref("PENDING");
const severity = ref("");

const findings = ref<Finding[]>([]);
const total = ref(0);
const page = ref(1);
const size = ref(20);
const loading = ref(false);
const error = ref<ApiError | null>(null);

const dialogVisible = ref(false);
const activeFinding = ref<Finding | null>(null);
const decision = ref<"CONFIRM" | "OVERTURN" | "UNCERTAIN">("CONFIRM");
const reason = ref("");
const submitting = ref(false);

const decisionOptions = Object.entries(REVIEW_DECISION_LABELS).map(([value, label]) => ({
  value: value as "CONFIRM" | "OVERTURN" | "UNCERTAIN",
  label,
}));

async function loadTasks(): Promise<void> {
  tasksLoading.value = true;
  tasksError.value = null;
  try {
    const result = await listTasks({ status: "COMPLETED", page: 1, size: 100 });
    tasks.value = result.items;
  } catch (err) {
    tasksError.value = err instanceof ApiError ? err : null;
  } finally {
    tasksLoading.value = false;
  }
}

async function loadFindings(): Promise<void> {
  if (!selectedTaskId.value) {
    findings.value = [];
    total.value = 0;
    return;
  }
  loading.value = true;
  error.value = null;
  try {
    const result = await listFindings(selectedTaskId.value, {
      page: page.value,
      size: size.value,
      humanDecision: humanDecision.value || undefined,
      severity: severity.value || undefined,
    });
    findings.value = result.items;
    total.value = result.total;
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
    findings.value = [];
    total.value = 0;
  } finally {
    loading.value = false;
  }
}

function applyFilter(): void {
  page.value = 1;
  void loadFindings();
}

function handlePageChange(next: number): void {
  page.value = next;
  void loadFindings();
}

watch(selectedTaskId, () => {
  page.value = 1;
  void loadFindings();
});

function openReview(finding: Finding): void {
  activeFinding.value = finding;
  decision.value = "CONFIRM";
  reason.value = finding.humanReason ?? "";
  dialogVisible.value = true;
}

async function submitReview(): Promise<void> {
  if (!activeFinding.value) {
    return;
  }
  if (!can("finding:review")) {
    ElMessage.error("当前 Token 无复核权限（需要 tasks:write）");
    return;
  }
  if (decision.value !== "CONFIRM" && !reason.value.trim()) {
    ElMessage.warning("推翻或无法判定时必须填写理由");
    return;
  }
  submitting.value = true;
  try {
    await reviewFinding(
      activeFinding.value.taskId,
      activeFinding.value.findingId,
      decision.value,
      reason.value.trim() || null,
    );
    ElMessage.success("复核结果已保存");
    dialogVisible.value = false;
    await loadFindings();
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      ElMessage.warning("该结论已被他人复核，已刷新列表");
      dialogVisible.value = false;
      await loadFindings();
    } else {
      ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "提交失败");
    }
  } finally {
    submitting.value = false;
  }
}

onMounted(async () => {
  await loadTasks();
  if (selectedTaskId.value) {
    await loadFindings();
  }
});
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>复核工作台</h2>
        <div class="subtitle">人工确认识别结论；权限由 tasks:write 控制</div>
      </div>
      <div class="toolbar">
        <el-button :loading="tasksLoading" @click="loadTasks">刷新任务</el-button>
        <el-button
          v-if="selectedTaskId"
          @click="router.push({ name: 'task-report', params: { id: selectedTaskId } })"
        >
          查看报告
        </el-button>
      </div>
    </div>

    <ErrorAlert v-if="tasksError" :error="tasksError" retryable @retry="loadTasks" />

    <el-card shadow="never">
      <div class="filters">
        <el-select
          v-model="selectedTaskId"
          filterable
          clearable
          placeholder="选择已完成任务"
          style="min-width: 320px"
          :loading="tasksLoading"
        >
          <el-option
            v-for="task in tasks"
            :key="task.taskId"
            :label="`${task.taskId} · ${formatDateTime(task.createdAt)}`"
            :value="task.taskId"
          />
        </el-select>
        <el-select v-model="humanDecision" style="width: 150px" @change="applyFilter">
          <el-option label="待复核" value="PENDING" />
          <el-option label="已确认" value="CONFIRMED" />
          <el-option label="已推翻" value="OVERTURNED" />
          <el-option label="无法判定" value="UNCERTAIN" />
          <el-option label="全部" value="" />
        </el-select>
        <el-select v-model="severity" clearable placeholder="严重度" style="width: 130px" @change="applyFilter">
          <el-option label="HIGH" value="HIGH" />
          <el-option label="MEDIUM" value="MEDIUM" />
          <el-option label="LOW" value="LOW" />
        </el-select>
        <el-button :loading="loading" :disabled="!selectedTaskId" @click="applyFilter">查询</el-button>
      </div>

      <el-alert
        v-if="!tasksLoading && !tasks.length"
        type="info"
        :closable="false"
        show-icon
        title="暂无已完成任务，完成分析后即可在此复核"
        class="task-alert"
      />

      <ErrorAlert v-if="error" :error="error" retryable @retry="loadFindings" />

      <el-table v-loading="loading" :data="findings" border stripe>
        <el-table-column label="类别" min-width="150">
          <template #default="{ row }">
            {{ row.category }}
            <span v-if="row.subCategory" class="muted">/ {{ row.subCategory }}</span>
          </template>
        </el-table-column>
        <el-table-column label="严重度" width="100">
          <template #default="{ row }">
            <el-tag :type="severityType(row.severity)" size="small">{{ row.severity }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatMs(row.startMs) }} – {{ formatMs(row.endMs) }}</template>
        </el-table-column>
        <el-table-column label="置信度" width="90">
          <template #default="{ row }">{{ formatScore(row.confidence) }}</template>
        </el-table-column>
        <el-table-column label="一致性" width="90">
          <template #default="{ row }">{{ row.agreement ?? "—" }}</template>
        </el-table-column>
        <el-table-column prop="explanation" label="说明" min-width="240" show-overflow-tooltip />
        <el-table-column label="复核状态" width="120">
          <template #default="{ row }">
            <el-tag v-if="row.humanDecision" size="small" type="success">
              {{ HUMAN_DECISION_LABELS[row.humanDecision] ?? row.humanDecision }}
            </el-tag>
            <el-tag v-else size="small" type="info">待复核</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" text @click="openReview(row)">
              {{ row.humanDecision ? "重新复核" : "复核" }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty
            :description="selectedTaskId ? '当前筛选条件下没有结论' : '请选择任务后查看结论'"
            :image-size="80"
          />
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          :current-page="page"
          :page-size="size"
          :total="total"
          layout="total, prev, pager, next"
          background
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <el-dialog v-model="dialogVisible" title="人工复核" width="520px">
      <template v-if="activeFinding">
        <el-descriptions :column="1" size="small" border class="dialog-meta">
          <el-descriptions-item label="结论">
            {{ activeFinding.category }}
            <span v-if="activeFinding.subCategory">/ {{ activeFinding.subCategory }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="说明">{{ activeFinding.explanation }}</el-descriptions-item>
        </el-descriptions>

        <el-form label-position="top">
          <el-form-item label="复核结论">
            <el-radio-group v-model="decision">
              <el-radio v-for="option in decisionOptions" :key="option.value" :value="option.value">
                {{ option.label }}
              </el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="理由">
            <el-input
              v-model="reason"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
              placeholder="推翻或无法判定时必填"
            />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitReview">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 16px;
}

.task-alert {
  margin-bottom: 12px;
}

.dialog-meta {
  margin-bottom: 16px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
