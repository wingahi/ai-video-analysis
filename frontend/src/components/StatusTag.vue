<script setup lang="ts">
import { computed } from "vue";
import { taskStatusLabel, taskStatusType } from "../utils/taskStatus";

const props = defineProps<{
  status: string;
  errorCode?: string | null;
}>();

const label = computed(() => taskStatusLabel(props.status));
const type = computed(() => taskStatusType(props.status));
</script>

<template>
  <span class="status-tag">
    <el-tag :type="type" size="small" effect="light">{{ label }}</el-tag>
    <el-tag v-if="props.errorCode" type="danger" size="small" effect="plain">
      {{ props.errorCode }}
    </el-tag>
  </span>
</template>

<style scoped>
.status-tag {
  display: inline-flex;
  gap: 4px;
  align-items: center;
}
</style>
