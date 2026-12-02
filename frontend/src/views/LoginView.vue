<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { useSessionStore } from "../stores/session";
import ErrorAlert from "../components/ErrorAlert.vue";
import type { ApiError } from "../api/http";

const route = useRoute();
const router = useRouter();
const session = useSessionStore();

const token = ref("");
const submitting = ref(false);
const error = ref<ApiError | Error | null>(null);

const expired = computed(() => route.query.expired === "1");

async function submit(): Promise<void> {
  if (!token.value.trim()) {
    error.value = new Error("请输入访问 Token");
    return;
  }
  submitting.value = true;
  error.value = null;
  try {
    await session.login(token.value);
    ElMessage.success("登录成功");
    const redirect =
      typeof route.query.redirect === "string" && route.query.redirect.startsWith("/")
        ? route.query.redirect
        : "/";
    await router.replace(redirect);
  } catch (err) {
    error.value = err instanceof Error ? err : new Error("登录失败");
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="login-page">
    <el-card class="login-card" shadow="never">
      <div class="brand">
        <h1>AI 视频人物分析</h1>
        <p class="muted">输入后端签发的访问 Token 进入控制台</p>
      </div>

      <el-alert
        v-if="expired"
        type="warning"
        :closable="false"
        show-icon
        title="登录状态已失效，请重新输入 Token"
        class="notice"
      />
      <ErrorAlert v-if="error" :error="error" />

      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="访问 Token">
          <el-input
            v-model="token"
            type="password"
            show-password
            placeholder="Bearer Token"
            autocomplete="off"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button
          type="primary"
          class="submit"
          :loading="submitting"
          native-type="submit"
          @click="submit"
        >
          登录
        </el-button>
      </el-form>

      <div class="help muted">
        <p>Token 保存在 sessionStorage，关闭标签页即失效；不会写入 URL 或本地日志。</p>
        <p>开发环境默认 Token 为 <code>dev-token</code>，生产环境请联系管理员获取。</p>
        <p>权限由后端 scope 决定，前端仅按 scope 控制入口展示。</p>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  background: linear-gradient(135deg, #eef2ff 0%, #f8fafc 45%, #e0f2fe 100%);
}

.login-card {
  width: 420px;
  max-width: calc(100vw - 32px);
  padding: 8px;
}

.brand h1 {
  margin: 0 0 6px;
  font-size: 22px;
}

.brand p {
  margin: 0 0 20px;
}

.notice {
  margin-bottom: 12px;
}

.submit {
  width: 100%;
}

.help {
  margin-top: 18px;
  line-height: 1.8;
}

.help p {
  margin: 0;
}

code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
}
</style>
