/**
 * 判定门禁目录（静态）。知识正文由外部 wgh-rag-system 知识库维护，
 * 本文件只提供任务创建时可选的规则包 ID 与展示名，不包含条款内容。
 */
export interface JudgingProfileOption {
  id: string;
  name: string;
  description: string;
}

export const JUDGING_PROFILES: JudgingProfileOption[] = [
  {
    id: "rp_community_v1",
    name: "通用社区",
    description: "通用社区内容合规判定门禁",
  },
  {
    id: "rp_ecommerce_v1",
    name: "电商广告",
    description: "电商广告与带货合规判定门禁",
  },
];

export const DEFAULT_JUDGING_PROFILE_ID = "rp_community_v1";
