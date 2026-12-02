<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { getReport, getReportHtml } from "../api/reports";
import { apiDownload, ApiError, saveBlob } from "../api/http";
import type { ReportPayload } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { useEvidenceUrls } from "../composables/useEvidenceUrls";
import { formatDateTime, formatMs, formatRatio, formatScore } from "../utils/format";
import { DECISION_LABELS, severityType } from "../utils/taskStatus";

const route = useRoute();
const router = useRouter();

const taskId = computed(() => String(route.params.id ?? ""));
const report = ref<ReportPayload | null>(null);
const loading = ref(false);
const error = ref<ApiError | null>(null);
const htmlLoading = ref(false);
const pdfLoading = ref(false);

const evidence = useEvidenceUrls(taskId.value);

const notReady = computed(() => error.value?.status === 409);
const notFound = computed(() => error.value?.status === 404);

const decisionLabel = computed(() =>
  report.value ? DECISION_LABELS[report.value.decision.result] ?? report.value.decision.result : "",
);

function openInTab(blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.target = "_blank";
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const data = await getReport(taskId.value);
    report.value = data;
    const keys = data.violations.flatMap((item) => item.evidence?.keyframes ?? []);
    if (keys.length) {
      await evidence.load(keys);
    } else {
      evidence.reset();
    }
  } catch (err) {
    report.value = null;
    error.value = err instanceof ApiError ? err : null;
  } finally {
    loading.value = false;
  }
}

async function openHtml(): Promise<void> {
  htmlLoading.value = true;
  try {
    const html = await getReportHtml(taskId.value);
    openInTab(new Blob([html], { type: "text/html;charset=utf-8" }));
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "HTML 报告获取失败");
  } finally {
    htmlLoading.value = false;
  }
}

async function downloadPdf(): Promise<void> {
  pdfLoading.value = true;
  try {
    const result = await apiDownload(
      `/api/v1/tasks/${encodeURIComponent(taskId.value)}/report`,
      { params: { format: "pdf" } },
    );
    saveBlob(result.blob, result.filename ?? `${taskId.value}.pdf`);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? `${err.code}: ${err.message}` : "PDF 报告下载失败");
  } finally {
    pdfLoading.value = false;
  }
}

async function refreshEvidence(): Promise<void> {
  const keys = (report.value?.violations ?? []).flatMap((item) => item.evidence?.keyframes ?? []);
  await evidence.load(keys);
}

function evidenceUrl(key: string): string {
  return evidence.urls.value[key] ?? "";
}

onMounted(load);
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>分析报告</h2>
        <div class="subtitle mono">{{ taskId }}</div>
      </div>
      <div class="toolbar">
        <el-button text type="primary" @click="router.push({ name: 'task-detail', params: { id: taskId } })">
          返回任务
        </el-button>
        <el-button v-if="report" :loading="loading" @click="load">刷新</el-button>
        <el-button v-if="report" :loading="htmlLoading" @click="openHtml">打开 HTML</el-button>
        <el-button v-if="report" :loading="pdfLoading" @click="downloadPdf">下载 PDF</el-button>
      </div>
    </div>

    <el-result
      v-if="notReady"
      icon="info"
      title="报告未就绪"
      sub-title="任务尚未完成，报告生成后可查看。"
    >
      <template #extra>
        <el-button type="primary" @click="router.push({ name: 'task-detail', params: { id: taskId } })">
          查看任务进度
        </el-button>
        <el-button @click="load">重新检查</el-button>
      </template>
    </el-result>

    <el-result
      v-else-if="notFound"
      icon="warning"
      title="报告不存在"
      sub-title="任务可能未完成或已删除。"
    >
      <template #extra>
        <el-button @click="router.push({ name: 'tasks' })">返回任务列表</el-button>
      </template>
    </el-result>

    <ErrorAlert v-else-if="error" :error="error" retryable @retry="load" />

    <el-skeleton v-else-if="loading" :rows="8" animated />

    <template v-else-if="report">
      <el-card shadow="never">
        <div class="decision-head">
          <div>
            <div class="decision-result">{{ decisionLabel }}</div>
            <div class="muted">{{ report.decision.summary }}</div>
          </div>
          <div class="decision-metrics">
            <div>
              <div class="muted">风险等级</div>
              <el-tag :type="report.decision.riskLevel === 'HIGH' ? 'danger' : 'warning'">
                {{ report.decision.riskLevel }}
              </el-tag>
            </div>
            <div>
              <div class="muted">置信度</div>
              <strong>{{ formatScore(report.decision.confidence) }}</strong>
            </div>
            <div>
              <div class="muted">一致性</div>
              <strong>{{ report.decision.agreement ?? "—" }}</strong>
            </div>
          </div>
        </div>
        <div class="muted">
          生成时间 {{ formatDateTime(report.processing.generatedAt) }} · 模板
          {{ report.processing.templateVersion ?? "—" }} · 规则包
          {{ report.rulePack.rulePackId }}@{{ report.rulePack.version }}
        </div>
      </el-card>

      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>质量评分</span>
            <span class="muted">
              总分 {{ formatScore(report.quality.score) }} · 等级 {{ report.quality.grade ?? "无" }}
              · 模式 {{ report.quality.scoringMode }}
            </span>
          </div>
        </template>
        <el-empty v-if="!Object.keys(report.quality.dimensions).length" description="无质量维度数据" :image-size="70" />
        <div v-else class="dimension-grid">
          <div v-for="(score, name) in report.quality.dimensions" :key="name" class="dimension">
            <div class="dimension-name">{{ name }}</div>
            <el-progress :percentage="Math.max(0, Math.min(100, Number(score)))" :stroke-width="10" />
          </div>
        </div>
      </el-card>

      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>违规结论（{{ report.violations.length }}）</span>
            <el-button
              v-if="report.violations.some((item) => item.evidence?.keyframes?.length)"
              size="small"
              :loading="evidence.loading.value"
              @click="refreshEvidence"
            >
              刷新证据链接
            </el-button>
          </div>
        </template>
        <el-empty v-if="!report.violations.length" description="未命中违规规则" :image-size="80" />
        <template v-else>
          <ErrorAlert v-if="evidence.error.value" :error="evidence.error.value" retryable @retry="refreshEvidence" />
          <el-collapse>
            <el-collapse-item v-for="item in report.violations" :key="item.findingId" :name="item.findingId">
              <template #title>
                <div class="violation-title">
                  <el-tag :type="severityType(item.severity)" size="small">{{ item.severity }}</el-tag>
                  <span>
                    {{ item.category }}
                    <span v-if="item.subCategory" class="muted">/ {{ item.subCategory }}</span>
                  </span>
                  <span class="muted">{{ formatMs(item.startMs) }} – {{ formatMs(item.endMs) }}</span>
                  <span class="muted">置信度 {{ formatScore(item.confidence) }}</span>
                </div>
              </template>

              <p class="explanation">{{ item.explanation }}</p>

              <el-descriptions :column="2" size="small" border class="violation-meta">
                <el-descriptions-item label="人物">{{ item.personId || "—" }}</el-descriptions-item>
                <el-descriptions-item label="一致性">
                  {{ item.agreement === null ? "—" : item.agreement }}
                </el-descriptions-item>
                <el-descriptions-item label="片段">{{ item.evidence?.segmentRef || "—" }}</el-descriptions-item>
                <el-descriptions-item label="时间点">{{ item.evidence?.tsMs ?? "—" }} ms</el-descriptions-item>
              </el-descriptions>

              <div v-if="item.evidence?.transcript" class="evidence-block">
                <div class="muted">转写依据</div>
                <pre class="evidence-text">{{ item.evidence.transcript }}</pre>
              </div>
              <div v-if="item.evidence?.ocrText" class="evidence-block">
                <div class="muted">OCR 依据</div>
                <pre class="evidence-text">{{ item.evidence.ocrText }}</pre>
              </div>

              <div v-if="item.evidence?.keyframes?.length" class="evidence-block">
                <div class="muted">关键帧证据</div>
                <div class="evidence-images">
                  <template v-for="key in item.evidence.keyframes" :key="key">
                    <el-image
                      v-if="evidenceUrl(key)"
                      :src="evidenceUrl(key)"
                      :preview-src-list="[evidenceUrl(key)]"
                      fit="cover"
                      class="evidence-image"
                    />
                    <el-tag v-else type="info" size="small">证据链接不可用（{{ key }}）</el-tag>
                  </template>
                </div>
              </div>

              <div v-if="item.ruleRefs?.length" class="evidence-block">
                <div class="muted">规则引用</div>
                <el-table :data="item.ruleRefs" size="small" border>
                  <el-table-column prop="ruleId" label="规则" width="140" />
                  <el-table-column prop="title" label="标题" min-width="160" />
                  <el-table-column prop="severity" label="严重度" width="90" />
                  <el-table-column prop="quote" label="引用" min-width="220" />
                </el-table>
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
      </el-card>

      <el-card shadow="never">
        <template #header>人物</template>
        <el-empty v-if="!report.persons.length" description="无人物轨迹" :image-size="70" />
        <el-table v-else :data="report.persons" border size="small">
          <el-table-column prop="personId" label="人物" min-width="120" />
          <el-table-column label="出镜时长" width="120">
            <template #default="{ row }">{{ formatMs(row.screenTimeMs) }}</template>
          </el-table-column>
          <el-table-column label="出镜占比" width="120">
            <template #default="{ row }">{{ formatRatio(row.screenTimeRatio) }}</template>
          </el-table-column>
          <el-table-column label="面部可见" width="120">
            <template #default="{ row }">{{ formatRatio(row.faceVisibilityRatio) }}</template>
          </el-table-column>
          <el-table-column label="置信度" width="110">
            <template #default="{ row }">{{ formatScore(row.confidence) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header>说话人</template>
        <el-empty v-if="!report.speakers?.length" description="无说话人分离结果" :image-size="70" />
        <el-table v-else :data="report.speakers" border size="small">
          <el-table-column prop="speakerId" label="说话人" min-width="140" />
          <el-table-column label="发言时长" width="130">
            <template #default="{ row }">{{ formatMs(row.speakingMs) }}</template>
          </el-table-column>
          <el-table-column label="发言占比" width="130">
            <template #default="{ row }">{{ formatRatio(row.speakingRatio) }}</template>
          </el-table-column>
          <el-table-column prop="turnCount" label="片段数" width="100" align="center" />
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header>处理信息</template>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="档位">{{ report.processing.profile }}</el-descriptions-item>
          <el-descriptions-item label="规则引用数">{{ report.processing.ruleCitations }}</el-descriptions-item>
          <el-descriptions-item label="Token 输入">{{ report.processing.tokens.in ?? "—" }}</el-descriptions-item>
          <el-descriptions-item label="Token 输出">{{ report.processing.tokens.out ?? "—" }}</el-descriptions-item>
          <el-descriptions-item label="估算成本">{{ report.processing.estimatedCost }}</el-descriptions-item>
          <el-descriptions-item label="窗口模型">{{ report.processing.windowModel ?? "—" }}</el-descriptions-item>
          <el-descriptions-item label="提示词版本">{{ report.processing.promptVersion ?? "—" }}</el-descriptions-item>
          <el-descriptions-item label="视频编码">{{ report.video.codec ?? "—" }}</el-descriptions-item>
          <el-descriptions-item label="视频时长">{{ formatMs(report.video.durationMs) }}</el-descriptions-item>
          <el-descriptions-item label="评分模式">
            {{ report.processing.scoringMode }}
            <span v-if="report.processing.calibrationId" class="muted">
              （{{ report.processing.calibrationId }}）
            </span>
          </el-descriptions-item>
          <el-descriptions-item label="分辨率">
            {{ report.video.width ?? "—" }} × {{ report.video.height ?? "—" }}
          </el-descriptions-item>
        </el-descriptions>
        <p class="muted disclaimer">{{ report.disclaimer }}</p>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
.decision-head {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.decision-result {
  font-size: 24px;
  font-weight: 600;
}

.decision-metrics {
  display: flex;
  gap: 28px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.dimension-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 16px;
}

.dimension-name {
  margin-bottom: 6px;
  font-size: 13px;
}

.violation-title {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.explanation {
  margin: 4px 0 12px;
  line-height: 1.7;
}

.violation-meta {
  margin-bottom: 12px;
}

.evidence-block {
  margin-top: 12px;
}

.evidence-text {
  margin: 6px 0 0;
  padding: 10px;
  border-radius: 6px;
  background: #f8fafc;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 13px;
}

.evidence-images {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 8px;
}

.evidence-image {
  width: 180px;
  height: 110px;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
}

.disclaimer {
  margin-top: 12px;
}
</style>
