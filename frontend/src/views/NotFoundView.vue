<script setup lang="ts">
import { useRouter } from "vue-router";

const router = useRouter();
</script>

<template>
  <div class="state-page">
    <el-result icon="warning" title="404 · 页面不存在" sub-title="请检查地址，或返回任务列表。">
      <template #extra>
        <el-button @click="router.push('/')">返回总览</el-button>
        <el-button type="primary" @click="router.push({ name: 'tasks' })">任务列表</el-button>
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
