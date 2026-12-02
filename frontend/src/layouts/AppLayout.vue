<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { useSessionStore } from "../stores/session";
import { usePermission, type Permission } from "../composables/usePermission";

const route = useRoute();
const router = useRouter();
const session = useSessionStore();
const { can } = usePermission();

interface MenuItem {
  path: string;
  title: string;
  icon: string;
  permission: Permission;
}

const menuItems: MenuItem[] = [
  { path: "/", title: "总览", icon: "Odometer", permission: "task:read" },
  { path: "/tasks", title: "任务", icon: "List", permission: "task:read" },
  { path: "/review", title: "复核工作台", icon: "Checked", permission: "finding:review" },
  { path: "/streams", title: "直播管理", icon: "VideoCamera", permission: "task:read" },
  { path: "/calibration", title: "评分校准", icon: "TrendCharts", permission: "scoring:read" },
  { path: "/eval", title: "评测平台", icon: "DataAnalysis", permission: "eval:read" },
  { path: "/settings", title: "系统设置", icon: "Setting", permission: "admin:webhook" },
];

const visibleItems = computed(() => menuItems.filter((item) => can(item.permission)));

const activeMenu = computed(() => {
  const segment = route.path.split("/")[1];
  return segment ? `/${segment}` : "/";
});

const roleLabel = computed(() => {
  if (session.scopes.includes("admin")) {
    return "管理员";
  }
  if (session.scopes.includes("tasks:write")) {
    return "运营 / 审核";
  }
  if (session.scopes.includes("tasks:read")) {
    return "只读";
  }
  return "无权限";
});

async function handleLogout(): Promise<void> {
  try {
    await ElMessageBox.confirm("退出后需要重新输入 Token，是否继续？", "退出登录", {
      type: "warning",
      confirmButtonText: "退出",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  session.logout();
  ElMessage.success("已退出登录");
  await router.replace({ name: "login" });
}
</script>

<template>
  <el-container class="layout">
    <el-aside class="aside" width="220px">
      <div class="brand">
        <div class="brand-title">AI 视频人物分析</div>
        <div class="brand-sub">控制台</div>
      </div>
      <el-menu :default-active="activeMenu" router class="menu">
        <el-menu-item v-for="item in visibleItems" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.title }}</span>
        </el-menu-item>
      </el-menu>
      <div class="aside-footer muted">仅展示后端 scope 允许的入口</div>
    </el-aside>

    <el-container>
      <el-header class="header" height="56px">
        <div class="header-title">{{ route.meta.title || "控制台" }}</div>
        <div class="header-right">
          <el-tag size="small" type="info" effect="plain">租户 {{ session.tenantId || "—" }}</el-tag>
          <el-tag size="small" effect="plain">{{ roleLabel }}</el-tag>
          <span class="muted mono">{{ session.tokenId || "—" }}</span>
          <el-button size="small" text type="primary" @click="handleLogout">退出</el-button>
        </div>
      </el-header>
      <el-main class="main">
        <router-view :key="route.path" />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100vh;
}

.aside {
  display: flex;
  flex-direction: column;
  background: #111827;
  color: #e5e7eb;
}

.brand {
  padding: 18px 20px 12px;
}

.brand-title {
  font-size: 15px;
  font-weight: 600;
  color: #f9fafb;
}

.brand-sub {
  margin-top: 4px;
  font-size: 12px;
  color: #9ca3af;
}

.menu {
  flex: 1;
  border-right: none;
  background: transparent;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: #cbd5e1;
  --el-menu-hover-bg-color: #1f2937;
  --el-menu-active-color: #ffffff;
}

.menu :deep(.el-menu-item.is-active) {
  background: #1f2937;
}

.aside-footer {
  padding: 12px 20px 18px;
  color: #6b7280;
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid #e5e7eb;
  background: #ffffff;
}

.header-title {
  font-size: 16px;
  font-weight: 600;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.main {
  padding: 20px;
  overflow-y: auto;
}
</style>
