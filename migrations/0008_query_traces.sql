-- FR-15-02 全链路追踪：一次提问的分阶段 span 与耗时。
-- TD-01 §10：tenant_id NOT NULL；无软删除列；无原生 ENUM；时间戳 timestamptz；
-- payload 不含提问原文（只存 span 名称/耗时/计数/状态）。
CREATE TABLE IF NOT EXISTS query_traces (
    trace_id    text        PRIMARY KEY,
    tenant_id   text        NOT NULL REFERENCES tenants(tenant_id),
    query_id    text        NOT NULL,
    payload     jsonb       NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_query_traces_tenant_query
    ON query_traces (tenant_id, query_id);
