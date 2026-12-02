<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox, type UploadFile } from "element-plus";
import {
  createDataset,
  deleteEvalSample,
  downloadRunReport,
  importEvalSamples,
  listDatasets,
  listEvalSamples,
  listRuns,
  runEvaluation,
} from "../api/evaluation";
import { listTasks } from "../api/tasks";
import { ApiError, saveBlob } from "../api/http";
import type {
  EvalDataset,
  EvalRun,
  EvalSample,
  EvalSampleInput,
  TaskSummary,
} from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { usePermission } from "../composables/usePermission";
import { formatDateTime, formatMs } from "../utils/format";

const { can } = usePermission();

const datasets = ref<EvalDataset[]>([]);
const datasetsLoading = ref(false);
const error = ref<ApiError | null>(null);
const selectedId = ref("");

const samples = ref<EvalSample[]>([]);
const sampleTotal = ref(0);
const samplePage = ref(1);
const samplesLoading = ref(false);
const samplesError = ref<ApiError | null>(null);

const runs = ref<EvalRun[]>([]);
const runTotal = ref(0);
const runPage = ref(1);
const runsLoading = ref(false);
const running = ref(false);

const tasks = ref<TaskSummary[]>([]);

const datasetDialog = ref(false);
const datasetSubmitting = ref(false);
const datasetForm = reactive({ name: "", description: "", rulePackId: "" });

const sampleDialog = ref(false);
const sampleSubmitting = ref(false);
const sampleForm = reactive({
  taskId: "",
  labeler: "",
  split: "TEST",
  violationsJson: "[]",
});

async function loadDatasets(): Promise<void> {
  datasetsLoading.value = true;
  error.value = null;
  try {
    const result = await listDatasets();
    datasets.value = result.items;
    if (!selectedId.value && result.items.length) {
      selectedId.value = result.items[0].datasetId;
    }
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
  } finally {
    datasetsLoading.value = false;
  }
}

async function loadSamples(): Promise<void> {
  if (!selectedId.value) {
    samples.value = [];
    sampleTotal.value = 0;
    return;
  }
  samplesLoading.value = true;
  samplesError.value = null;
  try {
    const result = await listEvalSamples(selectedId.value, samplePage.value, 20);
    samples.value = result.items;
    sampleTotal.value = result.total;
  } catch (err) {
    samplesError.value = err instanceof ApiError ? err : null;
  } finally {
    samplesLoading.value = false;
  }
}

async function loadRuns(): Promise<void> {
  if (!selectedId.value) {
    runs.value = [];
    runTotal.value = 0;
    return;
  }
  runsLoading.value = true;
  try {
    const result = await listRuns(selectedId.value, runPage.value, 20);
    runs.value = result.items;
    runTotal.value = result.total;
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "评测运行加载失败");
  } finally {
    runsLoading.value = false;
  }
}

async function selectDataset(datasetId: string): Promise<void> {
  selectedId.value = datasetId;
  samplePage.value = 1;
  runPage.value = 1;
  await Promise.all([loadSamples(), loadRuns()]);
}

async function submitDataset(): Promise<void> {
  if (!datasetForm.name.trim()) {
    ElMessage.warning("请填写评测集名称");
    return;
  }
  datasetSubmitting.value = true;
  try {
    const dataset = await createDataset({
      name: datasetForm.name.trim(),
      description: datasetForm.description || null,
      rulePackId: datasetForm.rulePackId || null,
    });
    ElMessage.success("评测集已创建");
    datasetDialog.value = false;
    datasetForm.name = "";
    datasetForm.description = "";
    datasetForm.rulePackId = "";
    await loadDatasets();
    await selectDataset(dataset.datasetId);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "创建失败");
  } finally {
    datasetSubmitting.value = false;
  }
}

function parseViolations(text: string): EvalSampleInput["violations"] {
  const parsed = JSON.parse(text) as unknown;
  if (!Array.isArray(parsed)) {
    throw new Error("violations 需为 JSON 数组");
  }
  return parsed.map((item, index) => {
    const record = item as Record<string, unknown>;
    if (!record.category) {
      throw new Error(`第 ${index + 1} 条缺少 category`);
    }
    if (record.startMs === undefined || record.endMs === undefined) {
      throw new Error(`第 ${index + 1} 条缺少 startMs/endMs`);
    }
    return {
      category: String(record.category),
      subCategory: record.subCategory ? String(record.subCategory) : null,
      severity: record.severity ? String(record.severity) : "UNKNOWN",
      startMs: Number(record.startMs),
      endMs: Number(record.endMs),
    };
  });
}

async function submitSample(): Promise<void> {
  if (!selectedId.value || !sampleForm.taskId || !sampleForm.labeler.trim()) {
    ElMessage.warning("请选择任务并填写标注人");
    return;
  }
  let violations: EvalSampleInput["violations"];
  try {
    violations = parseViolations(sampleForm.violationsJson);
  } catch (err) {
    ElMessage.error((err as Error).message);
    return;
  }
  sampleSubmitting.value = true;
  try {
    const result = await importEvalSamples(selectedId.value, [
      {
        taskId: sampleForm.taskId,
        labeler: sampleForm.labeler.trim(),
        split: sampleForm.split,
        violations,
      },
    ]);
    if (result.errors.length) {
      ElMessage.error(result.errors[0].message);
      return;
    }
    ElMessage.success("标注已保存");
    sampleDialog.value = false;
    await Promise.all([loadSamples(), loadDatasets()]);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "保存失败");
  } finally {
    sampleSubmitting.value = false;
  }
}

async function handleImportFile(file: UploadFile): Promise<void> {
  if (!file.raw || !selectedId.value) {
    return;
  }
  try {
    const parsed = JSON.parse(await file.raw.text()) as EvalSampleInput[];
    if (!Array.isArray(parsed) || !parsed.length) {
      ElMessage.error("文件需为 JSON 数组");
      return;
    }
    const result = await importEvalSamples(selectedId.value, parsed);
    ElMessage.success(`导入完成：新增 ${result.created}，更新 ${result.updated}，失败 ${result.errors.length}`);
    if (result.errors.length) {
      ElMessage.warning(result.errors[0].message);
    }
    await Promise.all([loadSamples(), loadDatasets()]);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "导入失败，请检查 JSON");
  }
}

async function handleDeleteSample(sample: EvalSample): Promise<void> {
  try {
    await ElMessageBox.confirm(`删除任务 ${sample.taskId} 的评测标注？`, "删除标注", { type: "warning" });
  } catch {
    return;
  }
  try {
    await deleteEvalSample(sample.datasetId, sample.sampleId);
    ElMessage.success("已删除");
    await Promise.all([loadSamples(), loadDatasets()]);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "删除失败");
  }
}

async function handleRun(): Promise<void> {
  if (!selectedId.value) {
    return;
  }
  try {
    await ElMessageBox.confirm(
      "将用评测集标注对比各任务已完成报告的结论，生成指标与 Markdown 报告；是否继续？",
      "运行离线评测",
      { type: "info", confirmButtonText: "开始评测" },
    );
  } catch {
    return;
  }
  running.value = true;
  try {
    const run = await runEvaluation(selectedId.value);
    if (run.status === "FAILED") {
      ElMessage.error(run.error || "评测失败：没有可用的任务报告");
    } else {
      ElMessage.success("评测完成");
    }
    await loadRuns();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "评测失败");
  } finally {
    running.value = false;
  }
}

async function handleDownload(run: EvalRun): Promise<void> {
  try {
    const result = await downloadRunReport(run.runId);
    saveBlob(result.blob, result.filename ?? `${run.runId}.md`);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "报告下载失败");
  }
}

function violationSummary(violations: EvalSample["violations"]): string {
  return violations.map((item) => `${item.category}@${formatMs(item.startMs)}`).join(" · ");
}

function handleSamplePage(next: number): void {
  samplePage.value = next;
  void loadSamples();
}

function handleRunPage(next: number): void {
  runPage.value = next;
  void loadRuns();
}

onMounted(async () => {
  await loadDatasets();
  if (selectedId.value) {
    await Promise.all([loadSamples(), loadRuns()]);
  }
  try {
    const result = await listTasks({ status: "COMPLETED", page: 1, size: 100 });
    tasks.value = result.items;
  } catch {
    tasks.value = [];
  }
});
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>评测平台</h2>
        <div class="subtitle">评测集与人工标注管理、离线指标计算与 Markdown 报告</div>
      </div>
      <div class="toolbar">
        <el-button :loading="datasetsLoading" @click="loadDatasets">刷新</el-button>
        <el-button v-if="can('eval:manage')" type="primary" @click="datasetDialog = true">
          新建评测集
        </el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="loadDatasets" />

    <el-row :gutter="16">
      <el-col :xs="24" :lg="7">
        <el-card shadow="never">
          <template #header>评测集</template>
          <el-empty v-if="!datasets.length" description="暂无评测集" :image-size="70" />
          <div v-else class="dataset-list">
            <div
              v-for="dataset in datasets"
              :key="dataset.datasetId"
              class="dataset-item"
              :class="{ active: dataset.datasetId === selectedId }"
              @click="selectDataset(dataset.datasetId)"
            >
              <div class="dataset-name">{{ dataset.name }}</div>
              <div class="muted">
                {{ dataset.sampleCount ?? 0 }} 个样本 · {{ dataset.status }}
              </div>
            </div>
          </div>
        </el-card>
      </el-col>

      <el-col :xs="24" :lg="17">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>评测标注</span>
              <div v-if="selectedId && can('eval:manage')" class="toolbar">
                <el-upload
                  :auto-upload="false"
                  :show-file-list="false"
                  accept="application/json"
                  :on-change="handleImportFile"
                >
                  <el-button size="small">导入 JSON</el-button>
                </el-upload>
                <el-button size="small" type="primary" @click="sampleDialog = true">新增标注</el-button>
                <el-button v-if="can('eval:run')" size="small" type="warning" :loading="running" @click="handleRun">
                  运行评测
                </el-button>
              </div>
            </div>
          </template>

          <ErrorAlert v-if="samplesError" :error="samplesError" retryable @retry="loadSamples" />
          <el-empty v-if="!selectedId" description="请选择左侧评测集" :image-size="80" />
          <template v-else>
            <el-table v-loading="samplesLoading" :data="samples" border stripe>
              <el-table-column label="任务" min-width="190">
                <template #default="{ row }"><span class="mono">{{ row.taskId }}</span></template>
              </el-table-column>
              <el-table-column prop="labeler" label="标注人" width="120" />
              <el-table-column prop="split" label="拆分" width="80" />
              <el-table-column label="标注结论" min-width="260">
                <template #default="{ row }">
                  <span v-if="row.violations.length" class="mono">
                    {{ violationSummary(row.violations) }}
                  </span>
                  <span v-else class="muted">无违规</span>
                </template>
              </el-table-column>
              <el-table-column label="创建时间" min-width="170">
                <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
              </el-table-column>
              <el-table-column v-if="can('eval:manage')" label="操作" width="90" fixed="right">
                <template #default="{ row }">
                  <el-button size="small" text type="danger" @click="handleDeleteSample(row)">删除</el-button>
                </template>
              </el-table-column>
              <template #empty>
                <el-empty description="暂无标注样本，导入或新增后再运行评测" :image-size="70" />
              </template>
            </el-table>
            <div class="pager">
              <el-pagination
                :current-page="samplePage"
                :page-size="20"
                :total="sampleTotal"
                layout="total, prev, pager, next"
                background
                @current-change="handleSamplePage"
              />
            </div>
          </template>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never">
      <template #header>评测运行</template>
      <el-table v-loading="runsLoading" :data="runs" border stripe>
        <el-table-column label="运行 ID" min-width="210">
          <template #default="{ row }"><span class="mono">{{ row.runId }}</span></template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110" />
        <el-table-column prop="sampleCount" label="样本" width="80" />
        <el-table-column label="P / R / F1" min-width="180">
          <template #default="{ row }">
            <span v-if="row.metrics && row.metrics.precision !== undefined">
              {{ row.metrics.precision }} / {{ row.metrics.recall }} / {{ row.metrics.f1 }}
            </span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="严重度一致率" width="120">
          <template #default="{ row }">{{ row.metrics?.severityAccuracy ?? "—" }}</template>
        </el-table-column>
        <el-table-column label="开始时间" min-width="170">
          <template #default="{ row }">{{ formatDateTime(row.startedAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.reportKey" size="small" text type="primary" @click="handleDownload(row)">
              下载报告
            </el-button>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无评测运行" :image-size="70" />
        </template>
      </el-table>
      <div class="pager">
        <el-pagination
          :current-page="runPage"
          :page-size="20"
          :total="runTotal"
          layout="total, prev, pager, next"
          background
          @current-change="handleRunPage"
        />
      </div>
    </el-card>

    <el-dialog v-model="datasetDialog" title="新建评测集" width="520px">
      <el-form label-position="top">
        <el-form-item label="名称">
          <el-input v-model="datasetForm.name" placeholder="例如 社区规则回归集" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="datasetForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="规则包 ID（可选）">
          <el-input v-model="datasetForm.rulePackId" placeholder="rp_community_v1" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="datasetDialog = false">取消</el-button>
        <el-button type="primary" :loading="datasetSubmitting" @click="submitDataset">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="sampleDialog" title="新增评测标注" width="620px">
      <el-form label-position="top">
        <el-form-item label="任务（仅已完成任务）">
          <el-select v-model="sampleForm.taskId" filterable placeholder="选择任务" style="width: 100%">
            <el-option
              v-for="task in tasks"
              :key="task.taskId"
              :label="`${task.taskId} · ${formatDateTime(task.createdAt)}`"
              :value="task.taskId"
            />
          </el-select>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="标注人">
              <el-input v-model="sampleForm.labeler" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="拆分">
              <el-select v-model="sampleForm.split" style="width: 100%">
                <el-option label="TEST" value="TEST" />
                <el-option label="DEV" value="DEV" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="违规标注（JSON 数组）">
          <el-input
            v-model="sampleForm.violationsJson"
            type="textarea"
            :rows="8"
            placeholder='[{"category":"AD_LAW","subCategory":"绝对化用语","severity":"HIGH","startMs":1000,"endMs":3000}]'
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="sampleDialog = false">取消</el-button>
        <el-button type="primary" :loading="sampleSubmitting" @click="submitSample">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.dataset-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dataset-item {
  padding: 10px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  cursor: pointer;
}

.dataset-item.active {
  border-color: var(--el-color-primary);
  background: #eff6ff;
}

.dataset-name {
  font-weight: 600;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
