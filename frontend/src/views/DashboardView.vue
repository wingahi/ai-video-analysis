<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import * as echarts from "echarts";
import { listTasks } from "../api/tasks";
import { listStreams } from "../api/streams";
import { ApiError } from "../api/http";
import type { StreamSource, TaskSummary } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import StatusTag from "../components/StatusTag.vue";
import { usePermission } from "../composables/usePermission";
import { formatDateTime } from "../utils/format";
import { isTaskFinished, taskStatusLabel } from "../utils/taskStatus";

const router = useRouter();
const { can } = usePermission();

const tasks = ref<TaskSummary[]>([]);
const streams = ref<StreamSource[]>([]);
const total = ref(0);
const loading = ref(false);
const error = ref<ApiError | null>(null);

const statusChartRef = ref<HTMLDivElement>();
const trendChartRef = ref<HTMLDivElement>();
let statusChart: echarts.ECharts | null = null;
let trendChart: echarts.ECharts | null = null;

const activeCount = computed(
  () => tasks.value.filter((item) => !isTaskFinished(item.status)).length,
);
const failedCount = computed(() => tasks.value.filter((item) => item.status === "FAILED").length);

const streamActiveCount = computed(
  () => streams.value.filter((item) => item.status === "ACTIVE").length,
);
const streamErrorCount = computed(
  () => streams.value.filter((item) => item.status === "ERROR").length,
);

const failureTop = computed(() => {
  const counter = new Map<string, number>();
  for (const item of tasks.value) {
    if (item.status !== "FAILED" || !item.errorCode) {
      continue;
    }
    counter.set(item.errorCode, (counter.get(item.errorCode) ?? 0) + 1);
  }
  return Array.from(counter.entries())
    .map(([code, count]) => ({ code, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 6);
});

const recentTasks = computed(() => tasks.value.slice(0, 8));

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function localDateKey(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function lastSevenDays(): { key: string; label: string }[] {
  const days: { key: string; label: string }[] = [];
  const now = new Date();
  for (let offset = 6; offset >= 0; offset -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - offset);
    days.push({
      key: `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
      label: `${date.getMonth() + 1}/${date.getDate()}`,
    });
  }
  return days;
}

function renderCharts(): void {
  if (!tasks.value.length) {
    return;
  }
  const statusCounter = new Map<string, number>();
  for (const item of tasks.value) {
    statusCounter.set(item.status, (statusCounter.get(item.status) ?? 0) + 1);
  }

  if (statusChartRef.value) {
    statusChart = statusChart ?? echarts.init(statusChartRef.value);
    statusChart.setOption({
      tooltip: { trigger: "item" },
      legend: { bottom: 0, type: "scroll" },
      series: [
        {
          type: "pie",
          radius: ["42%", "68%"],
          center: ["50%", "44%"],
          avoidLabelOverlap: true,
          itemStyle: { borderRadius: 6, borderColor: "#fff", borderWidth: 2 },
          label: { show: false },
          data: Array.from(statusCounter.entries()).map(([status, count]) => ({
            name: taskStatusLabel(status),
            value: count,
          })),
        },
      ],
    });
  }

  const days = lastSevenDays();
  const trendCounter = new Map<string, number>();
  for (const item of tasks.value) {
    if (!item.createdAt) {
      continue;
    }
    const key = localDateKey(item.createdAt);
    trendCounter.set(key, (trendCounter.get(key) ?? 0) + 1);
  }

  if (trendChartRef.value) {
    trendChart = trendChart ?? echarts.init(trendChartRef.value);
    trendChart.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 32, right: 16, top: 24, bottom: 28 },
      xAxis: { type: "category", data: days.map((day) => day.label) },
      yAxis: { type: "value", minInterval: 1 },
      series: [
        {
          type: "line",
          smooth: true,
          areaStyle: { opacity: 0.15 },
          data: days.map((day) => trendCounter.get(day.key) ?? 0),
        },
      ],
    });
  }
}

async function load(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    const [taskPage, streamResult] = await Promise.all([
      listTasks({ page: 1, size: 100 }),
      listStreams(),
    ]);
    tasks.value = taskPage.items;
    total.value = taskPage.total;
    streams.value = streamResult.items;
    await nextTick();
    renderCharts();
  } catch (err) {
    error.value = err instanceof ApiError ? err : null;
  } finally {
    loading.value = false;
  }
}

function resizeCharts(): void {
  statusChart?.resize();
  trendChart?.resize();
}

function openTask(row: TaskSummary): void {
  void router.push({ name: "task-detail", params: { id: row.taskId } });
}

onMounted(async () => {
  await load();
  window.addEventListener("resize", resizeCharts);
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", resizeCharts);
  statusChart?.dispose();
  trendChart?.dispose();
  statusChart = null;
  trendChart = null;
});
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>总览</h2>
        <div class="subtitle">任务状态、失败错误码与直播源健康度</div>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">刷新</el-button>
        <el-button type="primary" v-if="can('task:create')" @click="router.push({ name: 'task-create' })">新建任务</el-button>
      </div>
    </div>

    <ErrorAlert v-if="error" :error="error" retryable @retry="load" />

    <el-alert
      v-if="total > tasks.length"
      type="info"
      :closable="false"
      show-icon
      :title="`统计基于最近 ${tasks.length} 条任务，共 ${total} 条`"
    />

    <div class="metric-grid">
      <el-card shadow="never">
        <div class="metric-value">{{ total }}</div>
        <div class="metric-label">任务总数</div>
      </el-card>
      <el-card shadow="never">
        <div class="metric-value">{{ activeCount }}</div>
        <div class="metric-label">处理中 / 排队</div>
      </el-card>
      <el-card shadow="never">
        <div class="metric-value">{{ failedCount }}</div>
        <div class="metric-label">失败任务</div>
      </el-card>
      <el-card shadow="never">
        <div class="metric-value">
          {{ streamActiveCount }}
          <span class="muted">/ {{ streams.length }}</span>
        </div>
        <div class="metric-label">直播源运行中（异常 {{ streamErrorCount }}）</div>
      </el-card>
    </div>

    <el-row :gutter="16">
      <el-col :xs="24" :lg="12">
        <el-card shadow="never">
          <template #header>任务状态分布</template>
          <div v-show="tasks.length" ref="statusChartRef" class="chart" />
          <el-empty v-if="!tasks.length" description="暂无任务数据" :image-size="80" />
        </el-card>
      </el-col>
      <el-col :xs="24" :lg="12">
        <el-card shadow="never">
          <template #header>近 7 天任务量</template>
          <div v-show="tasks.length" ref="trendChartRef" class="chart" />
          <el-empty v-if="!tasks.length" description="暂无任务数据" :image-size="80" />
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16">
      <el-col :xs="24" :lg="10">
        <el-card shadow="never">
          <template #header>失败错误码 Top</template>
          <el-empty
            v-if="!failureTop.length"
            description="暂无失败任务"
            :image-size="70"
          />
          <el-table v-else :data="failureTop" size="small" border>
            <el-table-column prop="code" label="错误码" min-width="160" />
            <el-table-column prop="count" label="次数" width="90" align="center" />
          </el-table>
        </el-card>
      </el-col>
      <el-col :xs="24" :lg="14">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>最近任务</span>
              <el-button text type="primary" @click="router.push({ name: 'tasks' })">
                查看全部
              </el-button>
            </div>
          </template>
          <el-empty v-if="!recentTasks.length" description="暂无任务" :image-size="70" />
          <el-table v-else :data="recentTasks" size="small" @row-click="openTask">
            <el-table-column prop="taskId" label="任务" min-width="200">
              <template #default="{ row }">
                <span class="mono">{{ row.taskId }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="130">
              <template #default="{ row }">
                <StatusTag :status="row.status" :error-code="row.errorCode" />
              </template>
            </el-table-column>
            <el-table-column label="创建时间" min-width="170">
              <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.chart {
  height: 260px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
</style>
