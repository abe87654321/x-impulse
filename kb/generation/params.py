"""生成参数上下文（FR-08-11 生成参数在线配置）。

用 ContextVar 在单次请求内传递生效的生成参数，并发请求互不干扰。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass(frozen=True)
class GenerationParams:
    temperature: float = 0.0
    max_tokens: int | None = None
    language: str | None = None


_CURRENT: ContextVar[GenerationParams | None] = ContextVar("generation_params", default=None)


def current_generation_params() -> GenerationParams | None:
    return _CURRENT.get()


def set_generation_params(
    params: GenerationParams | None,
) -> Token[GenerationParams | None]:
    return _CURRENT.set(params)


def reset_generation_params(token: Token[GenerationParams | None]) -> None:
    _CURRENT.reset(token)


@contextmanager
def generation_params_scope(params: GenerationParams | None) -> Iterator[None]:
    token = _CURRENT.set(params)
    try:
        yield
    finally:
        _CURRENT.reset(token)


__all__ = [
    "GenerationParams",
    "current_generation_params",
    "generation_params_scope",
    "reset_generation_params",
    "set_generation_params",
]
