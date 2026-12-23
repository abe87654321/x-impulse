"""单篇重跑 —— FR-08-02。

管理员对单篇文档触发重跑：通过连接器重新拉取原文，走与同步相同的
解析 / 规范化 / 切分 / 索引流程（强制重切分，不受"内容未变跳过"影响）。
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, cast

from kb.indexing.models import ReindexOutcome
from kb.indexing.pipeline import IndexingPipeline
from kb.ingestion.contract import Connector, DocumentRef, Scope


class SourceDocumentNotFoundError(LookupError):
    """连接器当前源中已找不到该文档。"""


class SingleDocumentRerunner(Protocol):
    async def rerun_document(
        self, tenant_id: str, source_id: str, external_id: str
    ) -> ReindexOutcome: ...


ConnectorProvider = Callable[[str, str], Connector | Awaitable[Connector]]
PipelineProvider = Callable[[str, str, Connector], IndexingPipeline | Awaitable[IndexingPipeline]]


class DocumentRerunner:
    """按 source 构造连接器与流水线，强制重跑单篇文档。"""

    def __init__(
        self,
        *,
        connector_for: ConnectorProvider,
        pipeline_for: PipelineProvider,
    ) -> None:
        self._connector_for = connector_for
        self._pipeline_for = pipeline_for

    async def rerun_document(
        self, tenant_id: str, source_id: str, external_id: str
    ) -> ReindexOutcome:
        connector = await _resolve(self._connector_for(tenant_id, source_id))
        ref = await _find_ref(connector, external_id)
        if ref is None:
            raise SourceDocumentNotFoundError(external_id)
        pipeline = await _resolve(self._pipeline_for(tenant_id, source_id, connector))
        return await pipeline.index_ref(ref, force=True)


async def _find_ref(connector: Connector, external_id: str) -> DocumentRef | None:
    async for ref in connector.full_scan(Scope()):
        if ref.external_id == external_id:
            return ref
    return None


_T = TypeVar("_T")


async def _resolve(value: _T | Awaitable[_T]) -> _T:
    if inspect.isawaitable(value):
        return await cast(Awaitable[_T], value)
    return cast(_T, value)


__all__ = [
    "ConnectorProvider",
    "DocumentRerunner",
    "PipelineProvider",
    "SingleDocumentRerunner",
    "SourceDocumentNotFoundError",
]
