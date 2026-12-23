-- FR-14-07 人工干预：答案下架记录。
-- TD-01 §10：tenant_id NOT NULL；无软删除列；无原生 ENUM；时间戳 timestamptz；text 主键组合。
CREATE TABLE IF NOT EXISTS answer_takedowns (
    tenant_id       text        NOT NULL REFERENCES tenants(tenant_id),
    answer_id       text        NOT NULL REFERENCES answers(answer_id),
    reason          text        NOT NULL,
    taken_down_by   text        NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, answer_id),
    CONSTRAINT ck_answer_takedown_reason CHECK (length(trim(reason)) > 0)
);
CREATE INDEX IF NOT EXISTS ix_answer_takedowns_tenant
    ON answer_takedowns (tenant_id, created_at DESC);
