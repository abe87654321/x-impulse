"""本地演示/联调用的 Web 服务入口（带前端静态托管）。

用法：
    KB_EMBEDDER=hashing web/.venv/bin/uvicorn scripts.demo_web_server:app --port 18090

演示默认使用抽取式生成器与 hashing embedder（无外部模型）。生产部署请按
`docs/deployment.md` 配置真实环境变量，并由网关/IdP 注入身份头。
"""

from __future__ import annotations

import os

from kb.assembly import build_hybrid_retrieval_service_from_env, build_web_app_from_env
from kb.generation.answer_service import AnswerService, HybridRetrievalAdapter
from kb.generation.extractive import ExtractiveGenerator
from kb.generation.llm import (
    LLMConfig,
    OpenAICompatibleGenerator,
    build_generator_from_env,
)
from kb.retrieval.cache import build_query_cache_from_env


def _generator():  # noqa: ANN202 - Generator protocol from kb.generation.citations
    if os.environ.get("KB_GENERATOR"):
        return build_generator_from_env()
    base_url = os.environ.get("KB_LLM_BASE_URL")
    if base_url:
        return OpenAICompatibleGenerator(
            LLMConfig(
                base_url=base_url,
                model=os.environ.get("KB_LLM_MODEL", "local"),
                api_key=os.environ.get("KB_LLM_API_KEY", ""),
            )
        )
    return ExtractiveGenerator()


def create_app():  # noqa: ANN201 - ASGIApp
    os.environ.setdefault("KB_EMBEDDER", "hashing")
    cache = build_query_cache_from_env()
    retrieval = build_hybrid_retrieval_service_from_env(query_cache=cache)
    answers = AnswerService(HybridRetrievalAdapter(retrieval), _generator())
    return build_web_app_from_env(answers, retrieval=retrieval, query_cache=cache)


app = create_app()
