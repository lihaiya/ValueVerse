from typing import Any
from uuid import uuid4

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import ExternalMemoryMapping, WikiNode
from app.scripts.rebuild_cognee_memory import _doc_hash_for_node, _is_memory_backed_node, _memory_resource_for_node
from app.services.long_term_memory import (
    ExternalMemoryReference,
    LongTermMemoryProvider,
    MemoryScope,
    ProviderResult,
)
from app.services.llm_factory import LLMFactory, RuntimeLLMConfig
from app.services.memory import (
    COGNEE_LLM_DEFAULTS,
    MemoryClient,
    _as_bool,
    _cognee_model_name,
    _prepare_cognee_runtime,
    _dataset_name,
    _prepare_cognee_environment,
    _restore_cognee_llm_config,
    _snapshot_cognee_llm_config,
)


def test_prepare_cognee_environment_does_not_read_api_keys_from_environment() -> None:
    env = {
        "api_key": "legacy-shared-key",
        "LLM_API_KEY": "legacy-shared-key",
        "LLM_MODEL": "custom/model",
        "ENABLE_BACKEND_ACCESS_CONTROL": "false",
    }

    _prepare_cognee_environment(env)

    assert "LLM_API_KEY" not in env
    assert "api_key" not in env
    assert env["LLM_MODEL"] == "custom/model"
    assert env["LLM_PROVIDER"] == COGNEE_LLM_DEFAULTS["LLM_PROVIDER"]
    assert env["LLM_ENDPOINT"] == "https://api.minimaxi.com/v1"
    assert env["OPENAI_API_BASE"] == "https://api.minimaxi.com/v1"
    assert env["EMBEDDING_PROVIDER"] == "fastembed"
    assert env["EMBEDDING_MODEL"] == "jinaai/jina-embeddings-v2-base-zh"
    assert env["EMBEDDING_DIMENSIONS"] == "768"
    assert env["EMBEDDING_BATCH_SIZE"] == "16"
    assert env["TELEMETRY_DISABLED"] == "true"
    assert env["ENABLE_BACKEND_ACCESS_CONTROL"] == "true"


def test_prepare_cognee_environment_sets_persistent_fastembed_cache() -> None:
    env = {"STORAGE_DIR": "/app/storage"}

    _prepare_cognee_environment(env)

    assert env["HF_HOME"] == "/app/storage/huggingface"
    assert env["FASTEMBED_CACHE_PATH"] == "/app/storage/fastembed"


def test_fastembed_local_flag_parsing() -> None:
    assert _as_bool("true") is True
    assert _as_bool("1") is True
    assert _as_bool("false") is False
    assert _as_bool(None) is False


def test_cognee_runtime_updates_cached_llm_config(monkeypatch) -> None:
    from cognee.infrastructure.llm import get_llm_config

    snapshot = _snapshot_cognee_llm_config()

    def fake_get_config(**_: object) -> RuntimeLLMConfig:
        return RuntimeLLMConfig(
            profile_name="MiniMax",
            provider="minimax",
            endpoint="https://api.minimaxi.com/v1",
            model_name="MiniMax-M3",
            api_key="runtime-secret",
            temperature=0.2,
            max_tokens=32768,
        )

    monkeypatch.setattr(LLMFactory, "get_config", staticmethod(fake_get_config))
    try:
        workspace_id = uuid4()
        owner_user_id = uuid4()
        _prepare_cognee_runtime(workspace_id, owner_user_id)
        llm_config = get_llm_config()

        assert llm_config.llm_provider == "custom"
        assert llm_config.llm_model == "openai/MiniMax-M3"
        assert llm_config.llm_endpoint == "https://api.minimaxi.com/v1"
        assert llm_config.llm_api_key == "runtime-secret"
    finally:
        _restore_cognee_llm_config(snapshot)


def test_cognee_model_name_prefixes_minimax_for_litellm() -> None:
    assert _cognee_model_name("minimax", "MiniMax-M3") == "openai/MiniMax-M3"
    assert _cognee_model_name("minimax", "openai/MiniMax-M3") == "openai/MiniMax-M3"
    assert _cognee_model_name("openai", "gpt-4.1") == "gpt-4.1"


def test_dataset_name_requires_workspace_and_preserves_folder_scope() -> None:
    workspace_id = uuid4()

    assert _dataset_name({"workspace_id": workspace_id, "folder_path": "reports/annual"}) == (
        f"value_invest_wiki_ws_{str(workspace_id).replace('-', '_')}_reports_annual"
    )
    with pytest.raises(ValueError, match="workspace_id is required"):
        _dataset_name({"folder_path": "reports/annual"})


def test_rebuild_memory_resource_prefers_source_document_scope() -> None:
    workspace_id = uuid4()
    source_document_id = uuid4()
    source_node = WikiNode(
        workspace_id=workspace_id,
        title="source backed node",
        type="annual-report",
        yaml_meta={"source_document_id": str(source_document_id)},
        content_md="annual report",
    )
    standalone_node = WikiNode(
        workspace_id=workspace_id,
        title="standalone concept",
        type="general-concept",
        yaml_meta={},
        content_md="concept",
    )

    assert _memory_resource_for_node(source_node) == ("source_document", str(source_document_id))
    assert _memory_resource_for_node(standalone_node) == ("wiki_node", str(standalone_node.id))
    assert _is_memory_backed_node(source_node) is True
    assert _is_memory_backed_node(standalone_node) is False
    assert len(_doc_hash_for_node(standalone_node)) == 64


class FakeLongTermMemoryProvider(LongTermMemoryProvider):
    name = "fake"

    def __init__(self) -> None:
        self.deleted: list[ExternalMemoryReference] = []

    async def remember(
        self,
        content: str,
        dataset_name: str,
        scope: MemoryScope,
        metadata: dict[str, Any],
    ) -> ProviderResult:
        return ProviderResult(
            ok=True,
            backend="fake.remember",
            dataset_name=dataset_name,
            dataset_id=str(uuid4()),
            data_ids=[str(uuid4())],
            user_id=str(uuid4()),
        )

    async def recall(
        self,
        query: str,
        top_k: int,
        dataset_names: list[str],
        scope: MemoryScope,
    ) -> ProviderResult:
        return ProviderResult(ok=True, backend="fake.recall", items=[])

    async def forget(
        self,
        reference: ExternalMemoryReference,
        scope: MemoryScope,
    ) -> ProviderResult:
        self.deleted.append(reference)
        return ProviderResult(ok=True, backend="fake.delete-hard")


class FailingRememberProvider(FakeLongTermMemoryProvider):
    async def remember(
        self,
        content: str,
        dataset_name: str,
        scope: MemoryScope,
        metadata: dict[str, Any],
    ) -> ProviderResult:
        return ProviderResult(ok=False, backend="fake.remember", dataset_name=dataset_name, error="provider failed")


@pytest.mark.asyncio
async def test_external_mapping_drives_workspace_scoped_hard_delete() -> None:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    workspace_id = uuid4()
    other_workspace_id = uuid4()
    source_document_id = uuid4()
    provider = FakeLongTermMemoryProvider()

    with Session(engine) as session:
        client = MemoryClient(session=session, provider=provider)
        remembered = await client.remember(
            content="durable knowledge",
            metadata={"workspace_id": str(workspace_id), "source_document_id": str(source_document_id)},
            doc_hash="a" * 64,
            local_resource_id=str(source_document_id),
        )
        assert remembered["ok"] is True

        mapping = session.exec(select(ExternalMemoryMapping)).one()
        assert mapping.workspace_id == workspace_id
        assert mapping.sync_status == "synced"
        assert mapping.external_dataset_id
        assert mapping.external_data_id

        wrong_workspace = await client.forget(
            workspace_id=other_workspace_id,
            doc_hash="a" * 64,
        )
        assert wrong_workspace["ok"] is False
        assert provider.deleted == []

        deleted = await client.forget(
            workspace_id=workspace_id,
            local_resource_type="source_document",
            local_resource_id=str(source_document_id),
        )
        assert deleted["ok"] is True
        assert len(provider.deleted) == 1
        session.refresh(mapping)
        assert mapping.sync_status == "deleted"


@pytest.mark.asyncio
async def test_provider_failure_is_persisted_as_failed_sync_status() -> None:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    workspace_id = uuid4()

    with Session(engine) as session:
        result = await MemoryClient(session=session, provider=FailingRememberProvider()).remember(
            content="knowledge that cannot be synced",
            metadata={"workspace_id": str(workspace_id)},
            doc_hash="b" * 64,
        )

        assert result["ok"] is False
        mapping = session.exec(select(ExternalMemoryMapping)).one()
        assert mapping.sync_status == "failed"
        assert mapping.last_error == "provider failed"


@pytest.mark.asyncio
async def test_failed_mapping_without_external_ids_is_safe_to_forget() -> None:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    workspace_id = uuid4()
    source_document_id = uuid4()
    provider = FailingRememberProvider()

    with Session(engine) as session:
        client = MemoryClient(session=session, provider=provider)
        await client.remember(
            content="knowledge that cannot be synced",
            metadata={"workspace_id": str(workspace_id)},
            doc_hash="c" * 64,
            local_resource_id=str(source_document_id),
        )

        deleted = await client.forget(
            workspace_id=workspace_id,
            local_resource_type="source_document",
            local_resource_id=str(source_document_id),
        )

        assert deleted["ok"] is True
        assert deleted["deleted"] == 1
        assert provider.deleted == []
        mapping = session.exec(select(ExternalMemoryMapping)).one()
        assert mapping.sync_status == "deleted"
