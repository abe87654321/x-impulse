"""FR-08-11 生成参数在线配置：temperature / max_tokens 通过上下文生效。"""

from __future__ import annotations

import asyncio
import json

import pytest

from kb.generation.llm import LLMConfig, OpenAICompatibleGenerator
from kb.generation.params import GenerationParams, generation_params_scope
from kb.retrieval.models import RetrievedChunk
from tests.retrieval.fakes import make_record


def _evidence() -> tuple[RetrievedChunk, ...]:
    return (RetrievedChunk(record=make_record("c1"), score=1.0),)


def _capture_generator() -> tuple[OpenAICompatibleGenerator, list[dict]]:
    bodies: list[dict] = []

    def transport(url, headers, body, timeout):  # noqa: ANN001, ANN202
        del url, headers, timeout
        bodies.append(json.loads(body))
        return {"choices": [{"message": {"content": "答案。"}}]}

    generator = OpenAICompatibleGenerator(
        LLMConfig(base_url="http://llm", model="m"), transport=transport
    )
    return generator, bodies


def test_generation_params_scope_sets_temperature_and_max_tokens() -> None:
    generator, bodies = _capture_generator()
    with generation_params_scope(GenerationParams(temperature=0.3, max_tokens=128)):
        asyncio.run(generator.generate("q", _evidence()))

    assert bodies[0]["temperature"] == 0.3
    assert bodies[0]["max_tokens"] == 128


def test_default_generation_keeps_temperature_zero_and_no_max_tokens() -> None:
    generator, bodies = _capture_generator()
    asyncio.run(generator.generate("q", _evidence()))

    assert bodies[0]["temperature"] == 0
    assert "max_tokens" not in bodies[0]


def test_settings_service_round_trips_generation_params() -> None:
    from kb.governance.retrieval_settings import (
        GENERATION_MAX_TOKENS_KEY,
        GENERATION_TEMPERATURE_KEY,
        RetrievalSettingsError,
        RetrievalSettingsService,
    )
    from kb.governance.settings_service import ROLE_SYSTEM_ADMIN
    from kb.governance.settings_store import InMemorySettingsStore

    async def scenario():
        service = RetrievalSettingsService(InMemorySettingsStore())
        assert await service.generation_params_for("t1") == GenerationParams()
        await service.update(
            [ROLE_SYSTEM_ADMIN],
            "t1",
            {GENERATION_TEMPERATURE_KEY: 0.3, GENERATION_MAX_TOKENS_KEY: 128},
            updated_by="admin",
        )
        return await service.generation_params_for("t1")

    assert asyncio.run(scenario()) == GenerationParams(temperature=0.3, max_tokens=128)

    async def invalid():
        service = RetrievalSettingsService(InMemorySettingsStore())
        for key, value in (
            (GENERATION_TEMPERATURE_KEY, 3.0),
            (GENERATION_TEMPERATURE_KEY, -0.1),
            (GENERATION_TEMPERATURE_KEY, True),
            (GENERATION_MAX_TOKENS_KEY, 0),
            (GENERATION_MAX_TOKENS_KEY, 1.5),
        ):
            with pytest.raises(RetrievalSettingsError):
                await service.update(
                    [ROLE_SYSTEM_ADMIN], "t1", {key: value}, updated_by="admin"
                )

    asyncio.run(invalid())
