<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox, type UploadFile } from "element-plus";
import { listTasks } from "../api/tasks";
import {
  activateCalibration,
  createCalibration,
  createSample,
  deactivateCalibration,
  deleteSample,
  getActiveCalibration,
  importSamples,
  listCalibrations,
  listSamples,
} from "../api/scoring";
import { ApiError } from "../api/http";
import type {
  CalibrationRun,
  SampleInput,
  ScoringSample,
  TaskSummary,
} from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { usePermission } from "../composables/usePermission";
import { formatDateTime } from "../utils/format";

const { can } = usePermission();

const samples = ref<ScoringSample[]>([]);
const total = ref(0);
const page = ref(1);
const size = ref(20);
const samplesLoading = ref(false);
const samplesError = ref<ApiError | null>(null);

const calibrations = ref<CalibrationRun[]>([]);
const calibrationTotal = ref(0);
const calibrationsLoading = ref(false);
const active = ref<CalibrationRun | null>(null);
const activeError = ref<ApiError | null>(null);
const actionError = ref<ApiError | null>(null);
const computeLoading = ref(false);

const tasks = ref<TaskSummary[]>([]);

const dialogVisible = ref(false);
const submitting = ref(false);
const form = reactive({
  taskId: "",
  evaluator: "",
  overallScore: 80,
  grade: "",
  visual: undefined as number | undefined,
  audio: undefined as number | undefined,
  performance: undefined as number | undefined,
  expression: undefined as number | undefined,
  production: undefined as number | undefined,
  notes: "",
});

function metricValue(run: CalibrationRun, key: string): string {
  const value = run.metrics[key];
  return value === undefined || value === null ? "—" : String(value);
}

async function loadSamples(): Promise<void> {
  samplesLoading.value = true;
  samplesError.value = null;
  try {
    const result = await listSamples(page.value, size.value);
    samples.value = result.items;
    total.value = result.total;
  } catch (err) {
    samplesError.value = err instanceof ApiError ? err : null;
  } finally {
    samplesLoading.value = false;
  }
}

async function loadCalibrations(): Promise<void> {
  calibrationsLoading.value = true;
  activeError.value = null;
  try {
    const [history, current] = await Promise.all([listCalibrations(1, 20), getActiveCalibration()]);
    calibrations.value = history.items;
    calibrationTotal.value = history.total;
    active.value = current;
  } catch (err) {
    activeError.value = err instanceof ApiError ? err : null;
  } finally {
    calibrationsLoading.value = false;
  }
}

async function loadTasks(): Promise<void> {
  try {
    const result = await listTasks({ status: "COMPLETED", page: 1, size: 100 });
    tasks.value = result.items;
  } catch {
    tasks.value = [];
  }
}

function buildDimensions(): Record<string, number> {
  const dimensions: Record<string, number> = {};
  const mapping: Record<string, number | undefined> = {
    visual: form.visual,
    audio: form.audio,
    performance: form.performance,
    expression: form.expression,
    production: form.production,
  };
  for (const [name, value] of Object.entries(mapping)) {
    if (value !== undefined && value !== null) {
      dimensions[name] = value;
    }
  }
  return dimensions;
}

async function submitSample(): Promise<void> {
  if (!form.taskId || !form.evaluator.trim()) {
    ElMessage.warning("请选择任务并填写标注人");
    return;
  }
  submitting.value = true;
  try {
    await createSample({
      taskId: form.taskId,
      evaluator: form.evaluator.trim(),
      overallScore: form.overallScore,
      grade: form.grade || null,
      dimensions: buildDimensions(),
      notes: form.notes || null,
    });
    ElMessage.success("标注样本已保存");
    dialogVisible.value = false;
    await loadSamples();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "保存失败");
  } finally {
    submitting.value = false;
  }
}

async function handleDelete(sample: ScoringSample): Promise<void> {
  try {
    await ElMessageBox.confirm(`删除 ${sample.taskId} 的标注样本？`, "删除样本", {
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await deleteSample(sample.sampleId);
    ElMessage.success("已删除");
    await loadSamples();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "删除失败");
  }
}

async function handleImportFile(file: UploadFile): Promise<void> {
  if (!file.raw) {
    return;
  }
  try {
    const text = await file.raw.text();
    const parsed = JSON.parse(text) as SampleInput[];
    if (!Array.isArray(parsed) || parsed.length === 0) {
      ElMessage.error("文件需为 JSON 数组，且至少包含一个样本");
      return;
    }
    const result = await importSamples(parsed);
    ElMessage.success(`导入完成：新增 ${result.created}，更新 ${result.updated}，失败 ${result.errors.length}`);
    if (result.errors.length) {
      ElMessage.warning(result.errors[0].message);
    }
    await loadSamples();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "导入失败，请检查 JSON 格式");
  }
}

async function handleCompute(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "将基于当前全部人工标注样本拟合维度权重与等级阈值，需至少满足 CALIBRATION_MIN_SAMPLES，且样本五维评分齐全。",
      "计算校准",
      { type: "info", confirmButtonText: "开始计算" },
    );
  } catch {
    return;
  }
  computeLoading.value = true;
  actionError.value = null;
  try {
    const run = await createCalibration();
    ElMessage.success("校准已计算，可在历史中启用");
    calibrations.value = [run, ...calibrations.value];
    calibrationTotal.value += 1;
  } catch (err) {
    actionError.value = err instanceof ApiError ? err : null;
  } finally {
    computeLoading.value = false;
  }
}

async function handleActivate(run: CalibrationRun): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `启用校准 ${run.calibrationId} 后，新任务的质量评分将使用该权重与阈值，是否继续？`,
      "启用校准",
      { type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await activateCalibration(run.calibrationId);
    ElMessage.success("校准已启用");
    await loadCalibrations();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "启用失败");
  }
}

async function handleDeactivate(): Promise<void> {
  try {
    await ElMessageBox.confirm("停用后新任务回到默认评分规则，历史报告不受影响。", "停用校准", {
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await deactivateCalibration();
    ElMessage.success("校准已停用");
    await loadCalibrations();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "停用失败");
  }
}

function handlePageChange(next: number): void {
  page.value = next;
  void loadSamples();
}

onMounted(async () => {
  await Promise.all([loadSamples(), loadCalibrations(), loadTasks()]);
});
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>评分校准</h2>
        <div class="subtitle">用真实人工标注样本拟合维度权重与等级阈值；未启用时使用默认评分</div>
      </div>
      <div class="toolbar" v-if="can('scoring:write') || can('scoring:calibrate')">
        <el-upload
          :auto-upload="false"
          :show-file-list="false"
          accept="application/json"
          :on-change="handleImportFile"
        >
          <el-button v-if="can('scoring:write')">导入 JSON</el-button>
        </el-upload>
        <el-button v-if="can('scoring:write')" type="primary" @click="dialogVisible = true">
          新建标注
        </el-button>
        <el-button
          v-if="can('scoring:calibrate')"
          type="warning"
          :loading="computeLoading"
          @click="handleCompute"
        >
          计算校准
        </el-button>
      </div>
    </div>

    <ErrorAlert v-if="activeError" :error="activeError" retryable @retry="loadCalibrations" />
    <ErrorAlert v-if="actionError" :error="actionError" retryable @retry="handleCompute" />

    <el-card shadow="never">
      <template #header>当前生效校准</template>
      <template v-if="active">
        <div class="active-head">
          <div>
            <span class="mono">{{ active.calibrationId }}</span>
            <el-tag type="success" size="small" class="tag">ACTIVE</el-tag>
          </div>
          <el-button v-if="can('scoring:calibrate')" type="danger" plain size="small" @click="handleDeactivate">
            停用
          </el-button>
        </div>
        <el-descriptions :column="3" border>
          <el-descriptions-item label="样本数">{{ active.sampleCount }}</el-descriptions-item>
          <el-descriptions-item label="MAE（校准 / 基线）">
            {{ metricValue(active, "calibratedMae") }} / {{ metricValue(active, "baselineMae") }}
          </el-descriptions-item>
          <el-descriptions-item label="Spearman">{{ metricValue(active, "spearman") }}</el-descriptions-item>
          <el-descriptions-item label="等级一致率">
            {{ metricValue(active, "gradeAgreement") }}
          </el-descriptions-item>
          <el-descriptions-item label="启用时间">{{ formatDateTime(active.activatedAt) }}</el-descriptions-item>
          <el-descriptions-item label="方法">{{ active.config.method || "—" }}</el-descriptions-item>
        </el-descriptions>
        <div class="config-line muted">
          权重：
          <span v-for="(value, name) in active.config.weights" :key="name">{{ name }}={{ value }} </span>
          · 阈值：A {{ active.config.thresholds?.A }} / B {{ active.config.thresholds?.B }} / C
          {{ active.config.thresholds?.C }}
        </div>
      </template>
      <el-alert
        v-else
        type="info"
        :closable="false"
        show-icon
        title="当前未启用校准，报告使用默认评分权重与固定阈值"
      />
    </el-card>

    <el-card shadow="never">
      <template #header>人工标注样本（{{ total }}）</template>
      <ErrorAlert v-if="samplesError" :error="samplesError" retryable @retry="loadSamples" />
      <el-table v-loading="samplesLoading" :data="samples" border stripe>
        <el-table-column label="任务" min-width="210">
          <template #default="{ row }"><span class="mono">{{ row.taskId }}</span></template>
        </el-table-column>
        <el-table-column prop="evaluator" label="标注人" width="130" />
        <el-table-column prop="overallScore" label="总分" width="90" />
        <el-table-column prop="grade" label="等级" width="80">
          <template #default="{ row }">{{ row.grade || "—" }}</template>
        </el-table-column>
        <el-table-column label="维度分" min-width="260">
          <template #default="{ row }">
            <span v-if="Object.keys(row.dimensions).length" class="mono">
              {{ Object.entries(row.dimensions).map(([k, v]) => `${k}=${v}`).join(" · ") }}
            </span>
            <span v-else class="muted">仅整体分</span>
          </template>
        </el-table-column>
        <el-table-column prop="notes" label="备注" min-width="160" show-overflow-tooltip />
        <el-table-column label="创建时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column v-if="can('scoring:write')" label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text type="danger" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无人工标注样本，添加后即可计算校准" :image-size="80" />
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

    <el-card shadow="never">
      <template #header>校准历史（{{ calibrationTotal }}）</template>
      <el-table v-loading="calibrationsLoading" :data="calibrations" border stripe>
        <el-table-column label="校准 ID" min-width="210">
          <template #default="{ row }"><span class="mono">{{ row.calibrationId }}</span></template>
        </el-table-column>
        <el-table-column prop="sampleCount" label="样本" width="80" />
        <el-table-column label="MAE" width="130">
          <template #default="{ row }">
            {{ metricValue(row, "calibratedMae") }} / {{ metricValue(row, "baselineMae") }}
          </template>
        </el-table-column>
        <el-table-column label="Spearman" width="100">
          <template #default="{ row }">{{ metricValue(row, "spearman") }}</template>
        </el-table-column>
        <el-table-column label="等级一致率" width="110">
          <template #default="{ row }">{{ metricValue(row, "gradeAgreement") }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column v-if="can('scoring:calibrate')" label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status !== 'ACTIVE'"
              size="small"
              text
              type="primary"
              @click="handleActivate(row)"
            >
              启用
            </el-button>
            <span v-else class="muted">已生效</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无校准记录" :image-size="80" />
        </template>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" title="新建人工标注" width="620px">
      <el-form label-position="top">
        <el-form-item label="任务（仅已完成任务）">
          <el-select v-model="form.taskId" filterable placeholder="选择任务" style="width: 100%">
            <el-option
              v-for="task in tasks"
              :key="task.taskId"
              :label="`${task.taskId} · ${formatDateTime(task.createdAt)}`"
              :value="task.taskId"
            />
          </el-select>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="10">
            <el-form-item label="标注人">
              <el-input v-model="form.evaluator" placeholder="例如 reviewer-01" />
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="人工总分">
              <el-input-number v-model="form.overallScore" :min="0" :max="100" :precision="1" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="7">
            <el-form-item label="等级">
              <el-select v-model="form.grade" clearable placeholder="可选" style="width: 100%">
                <el-option label="A" value="A" />
                <el-option label="B" value="B" />
                <el-option label="C" value="C" />
                <el-option label="D" value="D" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <div class="muted dimension-tip">
          维度分用于拟合权重，五项齐全的样本才参与校准；只填总分也可保存，但不参与拟合。
        </div>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="visual"><el-input-number v-model="form.visual" :min="0" :max="100" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="audio"><el-input-number v-model="form.audio" :min="0" :max="100" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="performance"><el-input-number v-model="form.performance" :min="0" :max="100" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="expression"><el-input-number v-model="form.expression" :min="0" :max="100" style="width: 100%" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="production"><el-input-number v-model="form.production" :min="0" :max="100" style="width: 100%" /></el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="备注">
          <el-input v-model="form.notes" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitSample">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.active-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.tag {
  margin-left: 8px;
}

.config-line {
  margin-top: 10px;
  line-height: 1.8;
}

.dimension-tip {
  margin: 4px 0 10px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
