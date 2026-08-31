import asyncio
from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.models.financial import CustomDataSourceInput
from backend.app.services.custom_data_source_service import CustomDataSourceService


def make_service(tmp_path: Path) -> CustomDataSourceService:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "documents",
        neo4j_password="",
        qdrant_url="",
    )
    return CustomDataSourceService(settings.data_dir)


def test_create_list_update_delete_roundtrip(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    created = service.create(CustomDataSourceInput(
        name="企业信息 API",
        type="rest",
        endpoint="https://api.example.com/v1",
        api_key="secret",
        sync_schedule="每天 08:00",
    ))
    assert created.id.startswith("custom-")
    assert created.api_key_configured is True

    listed = service.list()
    assert len(listed) == 1
    assert listed[0].name == "企业信息 API"
    assert listed[0].api_key_configured is True

    # api_key 留空表示保留原值；名称和地址正常更新。
    updated = service.update(created.id, CustomDataSourceInput(
        name="企业信息 API v2",
        type="rest",
        endpoint="https://api.example.com/v2",
    ))
    assert updated.name == "企业信息 API v2"
    assert updated.endpoint == "https://api.example.com/v2"
    assert updated.api_key_configured is True

    # 不允许出现同名数据源。
    with pytest.raises(ValueError):
        service.create(CustomDataSourceInput(name="企业信息 API v2", type="rest", endpoint="https://other.example.com"))

    service.delete(created.id)
    assert service.list() == []
    with pytest.raises(KeyError):
        service.delete(created.id)


def test_connectivity_test_reports_unreachable_endpoint(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    created = service.create(CustomDataSourceInput(name="本地不可达", type="rest", endpoint="http://127.0.0.1:9/unreachable"))
    result = asyncio.run(service.test(created.id))
    assert result.success is False
