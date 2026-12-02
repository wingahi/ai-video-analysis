<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, type UploadFile, type UploadInstance } from "element-plus";
import { createTaskJson, createTaskUpload } from "../api/tasks";
import { ApiError } from "../api/http";
import type { TaskDetail } from "../api/types";
import ErrorAlert from "../components/ErrorAlert.vue";
import { DEFAULT_JUDGING_PROFILE_ID, JUDGING_PROFILES } from "../constants/judgingProfiles";
import { formatDateTime } from "../utils/format";
import { randomId } from "../utils/id";

const router = useRouter();
const uploadRef = ref<UploadInstance>();

const form = reactive({
  sourceType: "upload" as "upload" | "url",
  file: null as File | null,
  url: "",
  profile: "standard" as "fast" | "standard" | "deep",
  priority: "normal" as "low" | "normal" | "high",
  rulePackId: DEFAULT_JUDGING_PROFILE_ID,
  callbackUrl: "",
});

const judgingProfiles = JUDGING_PROFILES;
const submitting = ref(false);
const error = ref<ApiError | Error | null>(null);
const createdTask = ref<TaskDetail | null>(null);
const createdTaskId = computed(() => createdTask.value?.taskId ?? "");
const idempotencyKey = ref(randomId("idem"));

function regenerateKey(): void {
  idempotencyKey.value = randomId("idem");
}

watch(
  () => [
    form.sourceType,
    form.url,
    form.profile,
    form.priority,
    form.rulePackId,
    form.callbackUrl,
    form.file,
  ],
  regenerateKey,
);

function onFileChange(file: UploadFile): void {
  form.file = file.raw ?? null;
}

function onFileRemove(): void {
  form.file = null;
}

function validate(): string | null {
  if (form.sourceType === "upload" && !form.file) {
    return "请选择要上传的视频文件";
  }
  if (form.sourceType === "url") {
    const value = form.url.trim();
    if (!value) {
      return "请填写视频 URL";
    }
    if (!/^https?:\/\//i.test(value)) {
      return "视频 URL 必须以 http:// 或 https:// 开头";
    }
  }
  const callback = form.callbackUrl.trim();
  if (callback && !callback.startsWith("https://")) {
    return "回调地址必须使用 https://";
  }
  return null;
}

async function submit(): Promise<void> {
  const message = validate();
  if (message) {
    error.value = new Error(message);
    return;
  }
  submitting.value = true;
  error.value = null;
  createdTask.value = null;

  const callbackUrl = form.callbackUrl.trim() || undefined;
  const rulePackId = form.rulePackId || undefined;

  try {
    if (form.sourceType === "upload" && form.file) {
      const data = new FormData();
      data.append("file", form.file);
      data.append("profile", form.profile);
      data.append("priority", form.priority);
      data.append("language", "zh-CN");
      if (rulePackId) {
        data.append("rulePackId", rulePackId);
      }
      if (callbackUrl) {
        data.append("callbackUrl", callbackUrl);
      }
      createdTask.value = await createTaskUpload(data, idempotencyKey.value);
    } else {
      createdTask.value = await createTaskJson(
        {
          source: { type: "url", url: form.url.trim() },
          profile: form.profile,
          priority: form.priority,
          language: "zh-CN",
          rulePackId: rulePackId ?? null,
          callbackUrl: callbackUrl ?? null,
        },
        idempotencyKey.value,
      );
    }
    ElMessage.success("任务已创建并进入队列");
    regenerateKey();
  } catch (err) {
    error.value = err instanceof ApiError ? err : new Error("创建任务失败");
  } finally {
    submitting.value = false;
  }
}

function resetForm(): void {
  createdTask.value = null;
  error.value = null;
  form.file = null;
  form.url = "";
  form.callbackUrl = "";
  uploadRef.value?.clearFiles();
  regenerateKey();
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h2>新建任务</h2>
        <div class="subtitle">上传视频或提交 URL，后端完成接入后进入分析队列</div>
      </div>
      <el-button text type="primary" @click="router.push({ name: 'tasks' })">返回任务列表</el-button>
    </div>

    <ErrorAlert v-if="error" :error="error" />

    <el-result
      v-if="createdTask"
      icon="success"
      title="任务已创建"
      :sub-title="`任务 ${createdTask.taskId} 已进入队列`"
    >
      <template #extra>
        <el-button type="primary" @click="router.push({ name: 'task-detail', params: { id: createdTaskId } })">
          查看任务
        </el-button>
        <el-button @click="resetForm">再建一个</el-button>
      </template>
      <div class="created-meta muted">
        创建时间：{{ formatDateTime(createdTask.createdAt) }} · 档位：{{ createdTask.profile }}
      </div>
    </el-result>

    <el-card v-else shadow="never">
      <el-form label-position="top">
        <el-form-item label="视频来源">
          <el-radio-group v-model="form.sourceType">
            <el-radio-button value="upload">上传文件</el-radio-button>
            <el-radio-button value="url">填写 URL</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <el-form-item v-if="form.sourceType === 'upload'" label="视频文件">
          <el-upload
            ref="uploadRef"
            drag
            :auto-upload="false"
            :limit="1"
            :on-change="onFileChange"
            :on-remove="onFileRemove"
            accept="video/mp4,video/quicktime,video/x-matroska,video/x-msvideo,video/x-flv,video/webm"
          >
            <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
            <div class="el-upload__text">拖拽视频到此处，或<em>点击选择</em></div>
            <template #tip>
              <div class="el-upload__tip muted">
                支持 mp4 / mov / mkv / avi / flv / webm，单文件上限由后端 MAX_UPLOAD_BYTES 控制
              </div>
            </template>
          </el-upload>
        </el-form-item>

        <el-form-item v-else label="视频 URL">
          <el-input v-model="form.url" placeholder="https://example.com/video.mp4" clearable />
          <div class="muted">后端会下载该地址，需可公网或内网直接访问</div>
        </el-form-item>

        <el-row :gutter="16">
          <el-col :xs="24" :md="8">
            <el-form-item label="分析档位">
              <el-select v-model="form.profile" style="width: 100%">
                <el-option label="fast（快速）" value="fast" />
                <el-option label="standard（标准）" value="standard" />
                <el-option label="deep（深度）" value="deep" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item label="优先级">
              <el-select v-model="form.priority" style="width: 100%">
                <el-option label="low（低）" value="low" />
                <el-option label="normal（普通）" value="normal" />
                <el-option label="high（高）" value="high" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item label="语言">
              <el-input model-value="zh-CN（P0 仅支持）" disabled />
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
          <div class="muted">仅选择门禁目录；条款正文由外部知识库提供，导入与绑定见 knowledge-base/README.md</div>
        </el-form-item>

        <el-form-item label="回调地址（可选）">
          <el-input v-model="form.callbackUrl" placeholder="https://example.com/webhook" clearable />
          <div class="muted">仅支持 https://，回调签名由后端按密钥生成</div>
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="submitting" @click="submit">创建任务</el-button>
          <el-button @click="resetForm">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.created-meta {
  margin-top: 8px;
}
</style>
