-- FR-10-04 线上抽检：按比例抽取线上答案送人工评审并记录评分。
-- TD-01 §10：tenant_id NOT NULL；无软删除列；无原生 ENUM；时间戳 timestamptz；
-- 不存问题/答案原文，只存 answer_id 引用与评分。
CREATE TABLE IF NOT EXISTS online_review_samples (
    sample_id       text        PRIMARY KEY,
    tenant_id       text        NOT NULL REFERENCES tenants(tenant_id),
    answer_id       text        NOT NULL REFERENCES answers(answer_id),
    query_id        text        NOT NULL,
    status          text        NOT NULL DEFAULT 'pending',
    sample_rate     real        NOT NULL,
    reviewer_id     text,
    score           smallint,
    review_note     text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    reviewed_at     timestamptz,
    CONSTRAINT ck_ors_status CHECK (status IN ('pending', 'reviewed')),
    CONSTRAINT ck_ors_score CHECK (score IS NULL OR score BETWEEN 1 AND 5)
);
CREATE INDEX IF NOT EXISTS ix_online_review_tenant_status
    ON online_review_samples (tenant_id, status, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_online_review_answer
    ON online_review_samples (tenant_id, answer_id);
