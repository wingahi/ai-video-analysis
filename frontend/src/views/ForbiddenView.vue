<script setup lang="ts">
import { useRouter } from "vue-router";

const router = useRouter();
</script>

<template>
  <div class="state-page">
    <el-result icon="warning" title="403 · 无访问权限" sub-title="当前 Token 缺少该页面所需的 scope。">
      <template #extra>
        <el-button type="primary" @click="router.push('/')">返回总览</el-button>
      </template>
    </el-result>
  </div>
</template>

<style scoped>
.state-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
}
</style>
