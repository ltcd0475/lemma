"""Lightweight pure-Python singleton dependency container."""

import threading
from typing import Any, Callable, Dict, TypeVar

from application.facade import LearningApplication
from config.settings import settings
from database.asset_store import AssetStore
from database.document_processor import MathAwareDocumentProcessor
from database.document_router import DocumentRouter
from database.entity_resolver import AnchorEntityResolver
from database.gemini_extractor import GeminiStructureExtractor
from database.page_validator import PageBoundsValidator
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from application.ingestion_service import IngestionService
from orchestrator.key_pool import KeyPoolManager, RotatingLLMProxy, get_global_key_pool
from orchestrator.llm_factory import LLMFactory
from orchestrator.llm_service import LLMService
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.sleep_consolidator import SleepTimeConsolidator

T = TypeVar("T")


class _ConfigAdapter:
    """Compatibility wrapper supporting ``container.config.from_pydantic(settings)``."""

    def __init__(self, on_update: Callable[[], None]) -> None:
        self._settings = settings
        self._on_update = on_update
        self.has_custom_override = False

    def from_pydantic(self, new_settings: Any) -> None:
        self._settings = new_settings
        self.has_custom_override = new_settings is not settings
        self._on_update()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._settings, name)


class Container:
    """Singleton dependency container wired without external DI packages."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._singletons: Dict[str, Any] = {}
        self.config = _ConfigAdapter(on_update=self._singletons.clear)

    def _singleton(self, key: str, factory: Callable[[], T]) -> T:
        with self._lock:
            if key not in self._singletons:
                self._singletons[key] = factory()
            return self._singletons[key]

    def key_pool(self) -> KeyPoolManager:
        return get_global_key_pool()

    def _create_role_llm(
        self,
        *,
        role: str = "learning",
        temperature: float,
        max_tokens: int,
        top_p: float,
        json_mode: bool = False,
    ) -> Any:
        if not self.config.has_custom_override:
            return RotatingLLMProxy(
                self.key_pool(),
                role=role,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                json_mode=json_mode,
            )
        extra_kwargs: Dict[str, Any] = {}
        if json_mode:
            extra_kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return LLMFactory.create_llm(
            provider=self.config.llm_provider,
            model_name=self.config.llm_model_name,
            base_url=self.config.llm_base_url,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            openai_api_key=self.config.openai_api_key,
            groq_api_key=self.config.groq_api_key,
            google_api_key=self.config.google_api_key,
            anthropic_api_key=getattr(self.config, "anthropic_api_key", ""),
            deepseek_api_key=getattr(self.config, "deepseek_api_key", ""),
            llm_max_rpm=getattr(self.config, "llm_max_rpm", None),
            llm_max_retries=getattr(self.config, "llm_max_retries", 3),
            **extra_kwargs,
        )

    def vector_db(self) -> QdrantVectorStore:
        return self._singleton(
            "vector_db",
            lambda: QdrantVectorStore(
                host=self.config.qdrant_host,
                port=self.config.qdrant_port,
                api_key=self.config.qdrant_api_key,
                collection_name=self.config.vector_collection_name,
                local_data_dir=self.config.local_data_dir,
            ),
        )

    def graph_db(self) -> Neo4jManager:
        return self._singleton(
            "graph_db",
            lambda: Neo4jManager(
                uri=self.config.neo4j_uri,
                user=self.config.neo4j_user,
                password=self.config.neo4j_password,
                local_data_dir=self.config.local_data_dir,
            ),
        )

    def ingestion_llm(self) -> Any:
        return self._singleton(
            "ingestion_llm",
            lambda: self._create_role_llm(
                role="ingestion",
                temperature=self.config.ingestion_temperature,
                max_tokens=self.config.ingestion_max_token,
                top_p=self.config.ingestion_top_p,
                json_mode=True,
            ),
        )

    def learning_llm(self) -> Any:
        return self._singleton(
            "learning_llm",
            lambda: self._create_role_llm(
                role="learning",
                temperature=self.config.learning_temperature,
                max_tokens=self.config.learning_max_token,
                top_p=self.config.learning_top_p,
            ),
        )

    def qa_llm(self) -> Any:
        return self._singleton(
            "qa_llm",
            lambda: self._create_role_llm(
                role="qa",
                temperature=self.config.qa_temperature,
                max_tokens=self.config.qa_max_token,
                top_p=self.config.qa_top_p,
                json_mode=True,
            ),
        )

    def llm_service(self) -> LLMService:
        return self._singleton(
            "llm_service",
            lambda: LLMService(
                llm=self.ingestion_llm(),
                chat_llm=self.learning_llm(),
                key_pool=None if self.config.has_custom_override else self.key_pool(),
            ),
        )

    def support_agent(self) -> SupportAgent:
        return self._singleton(
            "support_agent",
            lambda: SupportAgent(
                llm=self.qa_llm(),
                stream_llm=self.learning_llm(),
            ),
        )

    def sleep_consolidator(self) -> SleepTimeConsolidator:
        return self._singleton(
            "sleep_consolidator",
            lambda: SleepTimeConsolidator(
                graph_db=self.graph_db(),
                vector_db=self.vector_db(),
                llm_service=self.llm_service(),
            ),
        )

    def multi_agent_runtime(self) -> MultiAgentRuntime:
        return self._singleton(
            "multi_agent_runtime",
            lambda: MultiAgentRuntime(
                llm_service=self.llm_service(),
                vector_db=self.vector_db(),
                graph_db=self.graph_db(),
                critic_enabled=self.config.critic_enabled,
                stream_agent_outputs=self.config.stream_agent_outputs,
                sleep_consolidator=self.sleep_consolidator(),
                asset_store=self.asset_store(),
            ),
        )

    def runtime_engine(self) -> RuntimeEngine:
        return self._singleton(
            "runtime_engine",
            lambda: RuntimeEngine(
                multi_agent_runtime=self.multi_agent_runtime(),
                vector_db=self.vector_db(),
                graph_db=self.graph_db(),
                support_agent=self.support_agent(),
                llm_service=self.llm_service(),
            ),
        )

    def page_bounds_validator(self) -> PageBoundsValidator:
        return self._singleton("page_bounds_validator", PageBoundsValidator)

    def gemini_extractor(self) -> GeminiStructureExtractor:
        return self._singleton(
            "gemini_extractor",
            lambda: GeminiStructureExtractor(
                api_key=self.config.google_api_key,
                key_pool=None if self.config.has_custom_override else self.key_pool(),
            ),
        )

    def fallback_document_processor(self) -> MathAwareDocumentProcessor:
        return self._singleton("fallback_document_processor", MathAwareDocumentProcessor)

    def asset_store(self) -> AssetStore:
        return self._singleton("asset_store", AssetStore)

    def document_processor(self) -> DocumentRouter:
        return self._singleton(
            "document_processor",
            lambda: DocumentRouter(
                gemini_extractor=self.gemini_extractor(),
                page_validator=self.page_bounds_validator(),
                fallback_processor=self.fallback_document_processor(),
                asset_store=self.asset_store(),
            ),
        )

    def entity_resolver(self) -> AnchorEntityResolver:
        return self._singleton(
            "entity_resolver",
            lambda: AnchorEntityResolver(
                vector_store=self.vector_db(),
                graph_store=self.graph_db(),
                llm_service=self.llm_service(),
            ),
        )

    def ingestion_service(self) -> IngestionService:
        return self._singleton(
            "ingestion_service",
            lambda: IngestionService(
                vector_store=self.vector_db(),
                graph_store=self.graph_db(),
                llm_service=self.llm_service(),
                document_processor=self.document_processor(),
                entity_resolver=self.entity_resolver(),
                asset_store=self.asset_store(),
            ),
        )

    def learning_application(self) -> LearningApplication:
        return self._singleton(
            "learning_application",
            lambda: LearningApplication(
                ingestion=self.ingestion_service(),
                runtime_engine=self.runtime_engine(),
                vector_store=self.vector_db(),
                graph_store=self.graph_db(),
                asset_store=self.asset_store(),
            ),
        )
