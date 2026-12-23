"""部署前数据库自检（需要数据库）。"""

from __future__ import annotations

import asyncio

import pytest

from kb.deploy_check import check_database

pytestmark = pytest.mark.integration


def test_deploy_check_database_tables_complete():
    report = asyncio.run(check_database())
    assert report["ok"] is True, report
    assert report["table_count"] == 36
