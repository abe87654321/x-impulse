-- FR-07-08 历史与收藏：服务端收藏表。
-- TD-01 §10：tenant_id NOT NULL；无软删除列；无原生 ENUM；时间戳 timestamptz。
CREATE TABLE IF NOT EXISTS user_favorites (
    tenant_id       text        NOT NULL REFERENCES tenants(tenant_id),
    principal_id    text        NOT NULL,
    answer_id       text        NOT NULL REFERENCES answers(answer_id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, principal_id, answer_id)
);
CREATE INDEX IF NOT EXISTS ix_user_favorites_tenant
    ON user_favorites (tenant_id, principal_id, created_at DESC);
