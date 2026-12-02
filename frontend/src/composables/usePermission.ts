import { useSessionStore } from "../stores/session";

export type Permission =
  | "task:create"
  | "task:read"
  | "task:cancel"
  | "task:retry"
  | "report:read"
  | "evidence:refresh"
  | "finding:review"
  | "task:export"
  | "stream:manage"
  | "video:delete"
  | "admin:webhook"
  | "scoring:read"
  | "scoring:write"
  | "scoring:calibrate"
  | "eval:read"
  | "eval:manage"
  | "eval:run";

const PERMISSION_SCOPE: Record<Permission, string> = {
  "task:create": "tasks:write",
  "task:read": "tasks:read",
  "task:cancel": "tasks:write",
  "task:retry": "tasks:write",
  "report:read": "tasks:read",
  "evidence:refresh": "tasks:read",
  "finding:review": "tasks:write",
  "task:export": "tasks:read",
  "stream:manage": "tasks:write",
  "video:delete": "videos:delete",
  "admin:webhook": "admin",
  "scoring:read": "tasks:read",
  "scoring:write": "tasks:write",
  "scoring:calibrate": "admin",
  "eval:read": "tasks:read",
  "eval:manage": "tasks:write",
  "eval:run": "admin",
};

export function usePermission() {
  const session = useSessionStore();
  const can = (permission: Permission): boolean => session.hasScope(PERMISSION_SCOPE[permission]);
  return { can };
}
