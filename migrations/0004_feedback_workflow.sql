-- FR-08-07 反馈处理闭环：分配专家、处理结果与更新时间。
-- TD-01 §10：tenant_id NOT NULL（继承自 feedback 原表）；无软删除列；无原生 ENUM；
-- 时间戳 timestamptz；主键仍为可读 text ID；无新增 PII 列。
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS assigned_to text;
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS resolution_note text;
ALTER TABLE feedback ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS ix_feedback_tenant_status
    ON feedback (tenant_id, status, created_at DESC);
