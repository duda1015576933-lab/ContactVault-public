/**
 * 软偏好字段清单（EX-17，口径以 backend/app/extract/fields.py 为准）。
 *
 * 共 8 个，含清单外补入的审美偏好/价值偏好：`fields.py:27-34` 的「喜好」模块有
 * 7 个偏好字段（感官/审美/物质/社交/知识/活动/价值），加上「生活状况」模块的
 * 生活状况（`fields.py:49`），都是 `evolving` 偏好类；早期统计清单只列了 6 个，
 * 漏了审美偏好、价值偏好（合计 23 条 pending），已由 scripts/pending_triage.py
 * 实测补齐：pending 合计 624 = 硬事实 60 + 软偏好 426（清单内 403 + 清单外 23）
 * + 其他 138。
 *
 * 背景：产品已决策 D2=C（不重抽） × D3=B（按字段分批），这批候选既不能靠
 * 「重抽」回收，也不能批量接受 / 批量拒绝 / 删除；正式口径是保持 pending、
 * 允许逐条手动采用，并在待确认区标注「旧单句结果、未复核、不可用于简报」。
 *
 * 后端虽有 GET /api/fields 可返回 volatility，但为待确认区新增一次请求会改变页面
 * 既有请求行为，这里只用前端常量清单做展示判定。
 *
 * 一致性由 `backend/tests/test_soft_pref_parity.py` 守护：改任一侧（字段集合或
 * module 分类）都必须同步，否则该测试会红。
 */
export const SOFT_PREFERENCE_FIELDS = [
  "活动偏好",
  "生活状况",
  "物质偏好",
  "知识偏好",
  "社交偏好",
  "感官偏好",
  "审美偏好",
  "价值偏好",
] as const;

export type SoftPreferenceField = (typeof SOFT_PREFERENCE_FIELDS)[number];

const SOFT_PREFERENCE_SET: ReadonlySet<string> = new Set<string>(SOFT_PREFERENCE_FIELDS);

/** 是否为「软偏好」类字段（旧单句结果、未复核、不可用于简报）。 */
export function isSoftPreferenceField(field: string): field is SoftPreferenceField {
  return SOFT_PREFERENCE_SET.has(field);
}