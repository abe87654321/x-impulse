-- FR-14-05 知识来源合规记录：授权依据与使用范围。
-- TD-01 §10：表已有 tenant_id NOT NULL；不新增表/枚举/软删除；
-- 字段为空表示未登记授权依据（生产索引入口应拒绝该源入库）。
ALTER TABLE sources ADD COLUMN IF NOT EXISTS authorization_basis text;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS usage_scope text;
