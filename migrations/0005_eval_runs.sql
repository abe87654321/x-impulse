-- FR-10 评测运行记录与回归对比。
-- TD-01 §10：tenant_id NOT NULL；无软删除列；无原生 ENUM；时间戳 timestamptz；
-- 主键 text；只存结构化指标与失败阶段，不落问题/答案原文（避免 PII 二次沉淀）。
CREATE TABLE IF NOT EXISTS eval_runs (
    run_id          text        PRIMARY KEY,
    tenant_id       text        NOT NULL REFERENCES tenants(tenant_id),
    set_id          text        NOT NULL REFERENCES eval_sets(set_id),
    set_version     text        NOT NULL,
    label           text        NOT NULL DEFAULT '',
    params          jsonb       NOT NULL DEFAULT '{}',
    metrics         jsonb       NOT NULL DEFAULT '{}',
    results         jsonb       NOT NULL DEFAULT '[]',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_eval_runs_tenant_set
    ON eval_runs (tenant_id, set_id, created_at DESC);
