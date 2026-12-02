import { createRouter, createWebHistory } from "vue-router";
import type { Permission } from "../composables/usePermission";
import { usePermission } from "../composables/usePermission";
import { useSessionStore } from "../stores/session";

declare module "vue-router" {
  interface RouteMeta {
    title?: string;
    permission?: Permission;
    public?: boolean;
  }
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: "/login",
      name: "login",
      component: () => import("../views/LoginView.vue"),
      meta: { title: "登录", public: true },
    },
    {
      path: "/",
      component: () => import("../layouts/AppLayout.vue"),
      children: [
        {
          path: "",
          name: "dashboard",
          component: () => import("../views/DashboardView.vue"),
          meta: { title: "总览", permission: "task:read" },
        },
        {
          path: "tasks",
          name: "tasks",
          component: () => import("../views/TaskListView.vue"),
          meta: { title: "任务列表", permission: "task:read" },
        },
        {
          path: "tasks/new",
          name: "task-create",
          component: () => import("../views/TaskCreateView.vue"),
          meta: { title: "新建任务", permission: "task:create" },
        },
        {
          path: "tasks/:id",
          name: "task-detail",
          component: () => import("../views/TaskDetailView.vue"),
          meta: { title: "任务详情", permission: "task:read" },
        },
        {
          path: "tasks/:id/report",
          name: "task-report",
          component: () => import("../views/ReportView.vue"),
          meta: { title: "分析报告", permission: "report:read" },
        },
        {
          path: "review",
          name: "review",
          component: () => import("../views/ReviewView.vue"),
          meta: { title: "复核工作台", permission: "finding:review" },
        },
        {
          path: "streams",
          name: "streams",
          component: () => import("../views/StreamsView.vue"),
          meta: { title: "直播管理", permission: "task:read" },
        },
        {
          path: "calibration",
          name: "calibration",
          component: () => import("../views/CalibrationView.vue"),
          meta: { title: "评分校准", permission: "scoring:read" },
        },
        {
          path: "eval",
          name: "evaluation",
          component: () => import("../views/EvaluationView.vue"),
          meta: { title: "评测平台", permission: "eval:read" },
        },
        {
          path: "settings",
          name: "settings",
          component: () => import("../views/SettingsView.vue"),
          meta: { title: "系统设置", permission: "admin:webhook" },
        },
      ],
    },
    {
      path: "/403",
      name: "forbidden",
      component: () => import("../views/ForbiddenView.vue"),
      meta: { title: "无访问权限", public: true },
    },
    {
      path: "/:pathMatch(.*)*",
      name: "not-found",
      component: () => import("../views/NotFoundView.vue"),
      meta: { title: "页面不存在", public: true },
    },
  ],
});

router.beforeEach(async (to) => {
  const session = useSessionStore();

  if (to.meta.public) {
    if (to.name === "login" && session.token) {
      return { name: "dashboard" };
    }
    return true;
  }

  if (!session.token) {
    return { name: "login", query: { redirect: to.fullPath } };
  }

  if (!session.me) {
    try {
      await session.restore();
    } catch {
      session.logout();
      return { name: "login", query: { redirect: to.fullPath } };
    }
  }

  if (to.meta.permission && !usePermission().can(to.meta.permission)) {
    return { name: "forbidden" };
  }

  return true;
});

router.afterEach((to) => {
  document.title = to.meta.title
    ? `${to.meta.title} · AI 视频人物分析`
    : "AI 视频人物分析";
});

export default router;
