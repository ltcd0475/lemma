import contextlib
import os
import shutil
import socket
import threading
import uuid
import time
from typing import Dict, Any, List, Optional
from qdrant_client import QdrantClient, models
from qdrant_client.models import PointStruct, VectorParams, Distance
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
from fastembed import TextEmbedding
from core.interfaces import IVectorStore, ILLMService


class LocalFastEmbedder:
    """Lightweight native FastEmbed wrapper replacing deprecated langchain-community."""

    DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    _MODEL_CACHE: Dict[tuple, Any] = {}
    _MODEL_LOCK = threading.Lock()

    def __init__(self, model_name: str = DEFAULT_MODEL, batch_size: int = 256):
        self.model_name = model_name
        self.batch_size = batch_size
        raw_threads = os.getenv("FASTEMBED_THREADS", "").strip()
        threads = int(raw_threads) if raw_threads.isdigit() and int(raw_threads) > 0 else None
        cache_key = (TextEmbedding, model_name, threads)
        with self._MODEL_LOCK:
            cached = self._MODEL_CACHE.get(cache_key)
            if cached is None:
                cached = (
                    TextEmbedding(model_name=model_name, threads=threads)
                    if threads is not None
                    else TextEmbedding(model_name=model_name)
                )
                self._MODEL_CACHE[cache_key] = cached
            self.model = cached

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        return [vec.tolist() for vec in self.model.embed(texts, batch_size=self.batch_size)]

    def embed_query(self, text: str) -> List[float]:
        return next(self.model.query_embed(text, batch_size=self.batch_size)).tolist()


# ==========================================
# QDRANT VECTOR STORE MANAGER
# ==========================================
class QdrantVectorStore(IVectorStore):
    def __init__(
        self,
        host: str = "localhost",
        port: int = 6333,
        api_key: str = None,
        collection_name: str = "math_curriculum_v4",
        local_data_dir: str = "data",
    ):
        """
        - Reason: Manage vector embeddings with durable local-disk storage and Docker dual-write / auto-sync.
        - Function: Always initializes durable local Qdrant storage (``data/qdrant_local``) alongside optional remote Qdrant,
          syncing bi-directionally when Docker Qdrant is available.
        """
        self.vector_name = "fast-paraphrase-multilingual-minilm-l12-v2"
        self.parent_coll = collection_name
        self.child_coll = f"{collection_name}_questions"
        self.memory_coll = "user_memory_v1"

        self.host = host
        self.port = port
        self.api_key = api_key
        self.local_data_dir = str(local_data_dir or "").strip()
        self.local_persist_enabled = bool(self.local_data_dir)
        self._sync_lock = threading.RLock()
        self._closed = False

        self.local_client: Optional[QdrantClient] = None
        self.remote_client: Optional[QdrantClient] = None
        self.remote_online = False

        if self.local_persist_enabled:
            qdrant_local_path = os.path.join(self.local_data_dir, "qdrant_local")
            os.makedirs(qdrant_local_path, exist_ok=True)
            self.local_client = QdrantClient(path=qdrant_local_path)

        self.remote_client = self._try_connect_remote(timeout=1.5)
        self.remote_online = self.remote_client is not None

        self.client = self.local_client if self.local_client is not None else self.remote_client
        if self.client is None:
            # Fallback if local_data_dir explicitly disabled and remote offline
            self.client = QdrantClient(location=":memory:")

        self.embed_model = LocalFastEmbedder()

        if self.local_client is not None:
            self._ensure_collections_and_indexes(self.local_client, create_indexes=False)
        if self.remote_online and self.remote_client is not None:
            self._ensure_collections_and_indexes(self.remote_client, create_indexes=True)
            if self.local_client is not None:
                self.sync_with_remote()

    def _try_connect_remote(self, timeout: float = 1.5) -> Optional[QdrantClient]:
        try:
            if not str(self.host).startswith("http") and not hasattr(QdrantClient, "assert_called"):
                with socket.create_connection((str(self.host), int(self.port)), timeout=0.3):
                    pass
            if str(self.host).startswith("http"):
                candidate = QdrantClient(
                    url=self.host,
                    api_key=self.api_key,
                    timeout=timeout,
                    check_compatibility=False,
                )
            else:
                candidate = QdrantClient(
                    host=self.host,
                    port=self.port,
                    api_key=self.api_key if self.api_key else None,
                    https=False,
                    timeout=timeout,
                    check_compatibility=False,
                )
            candidate.get_collections()
            return candidate
        except Exception as exc:
            print(f"[Qdrant] Remote unavailable ({self.host}:{self.port}), using local_disk: {exc}")
            return None

    def _write_targets(self) -> List[Any]:
        targets: List[Any] = []
        seen_ids: set[int] = set()
        candidates = [
            getattr(self, "local_client", None),
            getattr(self, "remote_client", None) if getattr(self, "remote_online", False) else None,
            getattr(self, "client", None),
        ]
        for target in candidates:
            if target is not None and id(target) not in seen_ids:
                seen_ids.add(id(target))
                targets.append(target)
        return targets

    def _run_on_targets(self, op_name: str, fn) -> None:
        lock = getattr(self, "_sync_lock", None) or contextlib.nullcontext()
        with lock:
            if getattr(self, "_closed", False):
                return
            for target in self._write_targets():
                try:
                    fn(target)
                except Exception as exc:
                    if target is getattr(self, "remote_client", None):
                        self.remote_online = False
                        print(f"[Qdrant] Remote dual-write fallback ({op_name}): {exc}")
                    else:
                        raise

    def close(self) -> None:
        """Close local embedded Qdrant file lock and remote client cleanly."""
        lock = getattr(self, "_sync_lock", None) or contextlib.nullcontext()
        with lock:
            self._closed = True
            seen_ids: set[int] = set()
            for attr in ("local_client", "remote_client", "client"):
                cli = getattr(self, attr, None)
                if cli is not None:
                    if id(cli) not in seen_ids:
                        seen_ids.add(id(cli))
                        try:
                            cli.close()
                        except Exception:
                            pass
                    setattr(self, attr, None)
            self.remote_online = False

    def check_or_reconnect(self) -> str:
        """Check remote Qdrant availability, auto-sync when online, else report durable local_disk."""
        remote = getattr(self, "remote_client", None)
        if remote is not None and self.remote_online:
            try:
                remote.get_collections()
                return "connected"
            except Exception:
                self.remote_online = False

        reconnected = self._try_connect_remote(timeout=1.0)
        if reconnected is not None:
            self.remote_client = reconnected
            self.remote_online = True
            self._ensure_collections_and_indexes(reconnected, create_indexes=True)
            if self.local_client is not None:
                self.sync_with_remote()
            return "connected"

        if getattr(self, "local_persist_enabled", False) and getattr(self, "local_client", None) is not None:
            return "local_disk"
        return "error"

    @staticmethod
    def _scroll_all_points(client: QdrantClient, collection_name: str) -> List[Any]:
        all_records: List[Any] = []
        offset = None
        while True:
            records, next_offset = client.scroll(
                collection_name=collection_name,
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=True,
            )
            all_records.extend(records or [])
            if next_offset is None or not records:
                break
            offset = next_offset
        return all_records

    def sync_with_remote(self) -> Dict[str, int]:
        """Bi-directionally sync points between durable local Qdrant and remote Docker Qdrant."""
        if not (self.remote_online and self.remote_client is not None and self.local_client is not None):
            return {"to_local": 0, "to_remote": 0}

        stats = {"to_local": 0, "to_remote": 0}
        with self._sync_lock:
            for coll in (self.parent_coll, self.child_coll, self.memory_coll):
                try:
                    local_records = self._scroll_all_points(self.local_client, coll)
                    remote_records = self._scroll_all_points(self.remote_client, coll)

                    local_map = {str(r.id): r for r in local_records}
                    remote_map = {str(r.id): r for r in remote_records}

                    missing_locally = [
                        PointStruct(
                            id=r.id,
                            vector=r.vector if isinstance(r.vector, dict) else {self.vector_name: r.vector},
                            payload=dict(r.payload or {}),
                        )
                        for rid, r in remote_map.items()
                        if rid not in local_map and r.vector is not None
                    ]
                    missing_remotely = [
                        PointStruct(
                            id=r.id,
                            vector=r.vector if isinstance(r.vector, dict) else {self.vector_name: r.vector},
                            payload=dict(r.payload or {}),
                        )
                        for lid, r in local_map.items()
                        if lid not in remote_map and r.vector is not None
                    ]

                    for i in range(0, len(missing_locally), 128):
                        batch = missing_locally[i : i + 128]
                        self.local_client.upsert(collection_name=coll, points=batch)
                        stats["to_local"] += len(batch)

                    for i in range(0, len(missing_remotely), 128):
                        batch = missing_remotely[i : i + 128]
                        self.remote_client.upsert(collection_name=coll, points=batch)
                        stats["to_remote"] += len(batch)
                except Exception as exc:
                    print(f"[Qdrant] Sync warning for {coll}: {exc}")
        return stats

    def _ensure_collections_and_indexes(self, client: Optional[QdrantClient] = None, *, create_indexes: bool = True) -> None:
        """Ensure Qdrant collections and payload indexes required by filters exist."""
        target = client or self.client
        if target is None:
            return
        collection_indexes = {
            self.parent_coll: ["source", "section", "type", "parent_id"],
            self.child_coll: ["source", "type", "parent_id"],
            self.memory_coll: ["user_id", "type", "turn_id"],
        }

        for coll, fields in collection_indexes.items():
            try:
                if not target.collection_exists(coll):
                    print(f"[*] Creating new collection: {coll}")
                    target.create_collection(
                        collection_name=coll,
                        vectors_config={self.vector_name: VectorParams(size=384, distance=Distance.COSINE)},
                    )

                if create_indexes:
                    for field in fields:
                        try:
                            target.create_payload_index(
                                collection_name=coll,
                                field_name=field,
                                field_schema=models.PayloadSchemaType.KEYWORD,
                            )
                        except Exception as exc:
                            if "already exists" not in str(exc).lower():
                                print(f"[Qdrant] Payload index notice for {coll}.{field}: {exc}")

            except Exception as exc:
                if "File exists" in str(exc):
                    print(f"[!] Warning: Directory for {coll} already exists on disk. Skipping creation.")
                else:
                    print(f"[X] Critical error ensuring collection {coll}: {exc}")

    def _reset_fastembed_cache(self) -> None:
        """Remove corrupted FastEmbed cache so the ONNX model can be downloaded again."""
        cache_paths = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp", "fastembed_cache"),
            os.path.join(os.environ.get("TEMP", ""), "fastembed_cache"),
        ]
        for cache_path in cache_paths:
            if cache_path and os.path.exists(cache_path):
                try:
                    shutil.rmtree(cache_path, ignore_errors=True)
                    print(f"[Qdrant] Cleared corrupted FastEmbed cache: {cache_path}")
                except Exception as exc:
                    print(f"[Qdrant] Could not clear FastEmbed cache {cache_path}: {exc}")

    def _reinitialize_embed_model(self) -> None:
        with LocalFastEmbedder._MODEL_LOCK:
            LocalFastEmbedder._MODEL_CACHE.clear()
        self.embed_model = LocalFastEmbedder()

    def _embed_query_safe(self, text: str) -> List[float]:
        try:
            return self.embed_model.embed_query(text)
        except Exception as exc:
            if "NO_SUCHFILE" not in str(exc) and "File doesn't exist" not in str(exc):
                raise
            print(f"[Qdrant] FastEmbed model cache appears corrupted: {exc}")
            self._reset_fastembed_cache()
            self._reinitialize_embed_model()
            return self.embed_model.embed_query(text)

    def _embed_documents_safe(self, texts: List[str]) -> List[List[float]]:
        try:
            return list(self.embed_model.embed_documents(texts))
        except Exception as exc:
            if "NO_SUCHFILE" not in str(exc) and "File doesn't exist" not in str(exc):
                raise
            print(f"[Qdrant] FastEmbed model cache appears corrupted: {exc}")
            self._reset_fastembed_cache()
            self._reinitialize_embed_model()
            return list(self.embed_model.embed_documents(texts))

    def upsert_section(self, text: str, metadata: dict, parent_id: str) -> None:
        """
        - Reason: To store the macro-context of a textbook section.
        - Function: Embeds raw text and saves it as a parent node.
        - Usage: Called during the data ingestion phase.
        - Parameters: text, metadata, parent_id.
        - Returns: None.
        """
        vector = self._embed_query_safe(text)
        payload = metadata.copy()
        payload["parent_id"] = parent_id
        payload["type"] = "section_anchor"
        payload["page_content"] = text

        point = PointStruct(id=parent_id, vector={self.vector_name: vector}, payload=payload)
        self._run_on_targets(
            "upsert_section",
            lambda cli: cli.upsert(collection_name=self.parent_coll, points=[point]),
        )

    def upsert_questions(self, qa_pairs: List[Dict[str, str]], parent_id: str, source_file: str) -> None:
        """
        - Function: Links multiple hypothetical questions and their key knowledge to a parent section.
        """
        if not qa_pairs:
            return

        questions = [qa["question"] for qa in qa_pairs]
        vectors = self._embed_documents_safe(questions)
        points = []

        for idx, (qa, vec) in enumerate(zip(qa_pairs, vectors)):
            valid_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{parent_id}_q_{idx}"))
            payload = {
                "page_content": qa["question"],
                "key_knowledge": qa.get("key_knowledge", ""),
                "parent_id": parent_id,
                "source": source_file,
                "type": "question"
            }
            # [FIXED]: Pass vector as a dictionary matching the named vector schema
            points.append(PointStruct(id=valid_id, vector={self.vector_name: vec}, payload=payload))

        self._run_on_targets(
            "upsert_questions",
            lambda cli: cli.upsert(collection_name=self.child_coll, points=points),
        )

    def upsert_curriculum_group(self, group_data: dict, parent_id: str, source_file: str, chapter: str,
                                section: str) -> None:
        """
        - Reason: To store the AOT roadmap and agent queues.
        - Function: Extracts the pre-assigned agents and saves them into the payload.
        - Usage: Core function for the new roadmap-driven architecture.
        - Parameters: group_data, parent_id, source_file, chapter, section.
        - Returns: None.
        """
        # Prioritize content_focus from the new schema
        vector_text = group_data.get("content_focus", "Empty teaching step")

        vector = self._embed_query_safe(vector_text)

        # Use deterministic UUID based on parent section and sequence ID to enforce OVERWRITE.
        seq_id = group_data.get("seq_id", 0)
        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{parent_id}_step_{seq_id}"))
        # Expose agent queue for the orchestrator
        required_agents = group_data.get("required_agents", ["concept", "formula", "example"])

        payload = {
            "source": source_file,
            "chapter": chapter,
            "section": section,
            "parent_id": parent_id,
            "type": "curriculum_group",
            "required_agents": required_agents,
            "curriculum_data": group_data
        }

        point = PointStruct(id=point_id, vector={self.vector_name: vector}, payload=payload)
        self._run_on_targets(
            "upsert_curriculum_group",
            lambda cli: cli.upsert(collection_name=self.parent_coll, points=[point]),
        )

    def get_curriculum_groups(self, target_file: str, target_section: str) -> List[Dict[str, Any]]:
        """
        - Function: Retrieves pre-compiled roadmap steps.
        - Returns: Sorted list of teaching steps.
        """
        try:
            query_filter = models.Filter(
                must=[
                    models.FieldCondition(key="source", match=models.MatchValue(value=target_file)),
                    models.FieldCondition(key="section", match=models.MatchValue(value=target_section)),
                    models.FieldCondition(key="type", match=models.MatchValue(value="curriculum_group"))
                ]
            )

            records, _ = self.client.scroll(
                collection_name=self.parent_coll,
                scroll_filter=query_filter,
                limit=100,
                with_payload=True
            )

            groups = []
            for r in records:
                if r.payload and "curriculum_data" in r.payload:
                    groups.append(r.payload["curriculum_data"])

            groups.sort(key=lambda x: x.get("seq_id", 0))
            return groups
        except Exception as e:
            print(f"[!] Qdrant Scroll Error: {str(e)}")
            # Return empty list to prevent UI crash
            return []

    def get_section_exact(self, target_file: str, target_section: str) -> List[Dict[str, Any]]:
        """
        - Function: Direct text retrieval by metadata match.
        """
        conditions = []
        if target_file:
            conditions.append(models.FieldCondition(key="source", match=models.MatchValue(value=target_file)))
        if target_section:
            conditions.append(models.FieldCondition(key="section", match=models.MatchValue(value=target_section)))

        filter_query = models.Filter(must=conditions) if conditions else None

        records, _ = self.client.scroll(
            collection_name=self.parent_coll,
            scroll_filter=filter_query,
            limit=1000,
            with_payload=True
        )

        return [{"page_content": r.payload.get("page_content", ""), "metadata": r.payload} for r in records]

    def probe_candidate_sections(
        self,
        query: str,
        target_file: str = "",
        limit: int = 4,
    ) -> List[Dict[str, Any]]:
        """Fast (~5ms) zero-LLM vector probe returning top candidate sections with similarity scores."""
        if not query or not str(query).strip():
            return []

        conditions = []
        if target_file:
            conditions.append(models.FieldCondition(key="source", match=models.MatchValue(value=target_file)))
        filter_query = models.Filter(must=conditions) if conditions else None
        query_vector = self._embed_query_safe(query)

        response = self.client.query_points(
            collection_name=self.child_coll,
            query=query_vector,
            using=self.vector_name,
            query_filter=filter_query,
            limit=max(1, min(int(limit or 4), 12)),
        )
        points = list(getattr(response, "points", None) or [])
        if not points:
            return []

        best_by_parent: Dict[str, Dict[str, Any]] = {}
        for pt in points:
            payload = getattr(pt, "payload", None) or {}
            pid = str(payload.get("parent_id") or "").strip()
            if not pid:
                continue
            score = float(getattr(pt, "score", 0.0) or 0.0)
            prev = best_by_parent.get(pid)
            if prev is None or score > prev["score"]:
                best_by_parent[pid] = {
                    "score": score,
                    "key_knowledge": str(payload.get("key_knowledge") or ""),
                }

        unique_pids = list(best_by_parent.keys())
        if not unique_pids:
            return []

        parent_records, _ = self.client.scroll(
            collection_name=self.parent_coll,
            scroll_filter=models.Filter(must=[models.HasIdCondition(has_id=unique_pids)]),
            limit=len(unique_pids),
            with_payload=True,
        )

        probed: List[Dict[str, Any]] = []
        for rec in parent_records or []:
            meta = dict(getattr(rec, "payload", None) or {})
            if meta.get("type") == "curriculum_group":
                continue
            pid = str(getattr(rec, "id", "") or "")
            hit_info = best_by_parent.get(pid, {"score": 0.0, "key_knowledge": ""})
            meta["matched_knowledge"] = hit_info["key_knowledge"]
            probed.append({
                "score": float(hit_info["score"]),
                "parent_id": pid,
                "source": str(meta.get("source") or ""),
                "section": str(meta.get("section") or ""),
                "page_content": str(meta.get("page_content") or ""),
                "metadata": meta,
            })

        probed.sort(key=lambda item: item["score"], reverse=True)
        return probed

    def search_candidates_and_fetch_parent(self, query: str, llm_service: ILLMService, target_file: str = "") -> List[Dict[str, Any]]:
        """
        - Function: Advanced HyDE search with semantic reranking.
        """
        conditions = []
        if target_file:
            conditions.append(models.FieldCondition(key="source", match=models.MatchValue(value=target_file)))

        filter_query = models.Filter(must=conditions) if conditions else None
        query_vector = self._embed_query_safe(query)

        response = self.client.query_points(
            collection_name=self.child_coll,
            query=query_vector,
            using=self.vector_name,
            query_filter=filter_query,
            limit=5
        )
        results = response.points

        if not results:
            return []

        candidates = [
            {
                "question": r.payload.get("page_content", ""), 
                "parent_id": r.payload.get("parent_id"),
                "key_knowledge": r.payload.get("key_knowledge", "")
            }
            for r in results
        ]

        best_parent_ids = llm_service.rerank_candidate_questions(query, candidates)
        if not best_parent_ids:
            return []

        # Fetch all unique parent sections (limit to top 2 for token safety)
        best_parent_ids = best_parent_ids[:2]
        
        parent_records, _ = self.client.scroll(
            collection_name=self.parent_coll,
            scroll_filter=models.Filter(must=[models.HasIdCondition(has_id=best_parent_ids)]),
            limit=len(best_parent_ids),
            with_payload=True
        )

        final_results = []
        for r in parent_records:
            meta = r.payload.copy()
            
            # Find any candidate that points to this parent to get its micro-context
            related_candidate = next((c for c in candidates if c["parent_id"] == r.id), candidates[0])
            meta["matched_knowledge"] = related_candidate.get("key_knowledge", "")
            
            final_results.append({"page_content": r.payload.get("page_content", ""), "metadata": meta})

        return final_results

    def upsert_user_memory(self, user_id: str, turn_id: str, query: str, answer: str, summary: str):
        # Embed the summary (or query + summary) for semantic matching
        vector = self._embed_query_safe(summary)
        payload = {
            "user_id": user_id,
            "turn_id": turn_id,
            "raw_query": query,
            "raw_answer": answer,
            "summary": summary,
            "type": "episodic_memory",
            "timestamp": int(time.time())
        }
        point = PointStruct(id=turn_id, vector={self.vector_name: vector}, payload=payload)
        self._run_on_targets(
            "upsert_user_memory",
            lambda cli: cli.upsert(collection_name=self.memory_coll, points=[point]),
        )

    def search_semantic_memory(self, user_id: str, query: str, limit: int = 5) -> List[Dict]:
        query_vector = self._embed_query_safe(query)
        # MUST filter by user_id for multi-tenant isolation
        user_filter = models.Filter(must=[models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id))])
        
        response = self.client.query_points(
            collection_name=self.memory_coll,
            query= query_vector,
            using=self.vector_name,
            query_filter=user_filter,
            limit=limit
        )
        
        results = response.points

        return [r.payload for r in results if hasattr(r, 'payload') and r.payload]

    def delete_user_history(self, user_id: str = "guest_01") -> None:

        delete_filter = models.Filter(
            must=[
                models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id))
            ]
        )
        try:
            self._run_on_targets(
                "delete_user_history",
                lambda cli: cli.delete(
                    collection_name=self.memory_coll,
                    points_selector=models.FilterSelector(filter=delete_filter),
                ),
            )
            print(f"[Qdrant] Removed episodic memory about: {user_id}")
        except Exception as e:
            print(f"[Qdrant] Error when removing history of {user_id}: {e}")

    def delete_turns_by_ids(self, user_id: str, turn_ids: List[str]) -> int:
        """Delete specific episodic memory points matching turn_id for scoped chat cleanup."""
        clean_ids = [str(tid).strip() for tid in (turn_ids or []) if str(tid).strip()]
        if not clean_ids:
            return 0
        delete_filter = models.Filter(
            must=[
                models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id)),
                models.FieldCondition(key="turn_id", match=models.MatchAny(any=clean_ids)),
            ]
        )
        try:
            self._run_on_targets(
                "delete_turns_by_ids",
                lambda cli: cli.delete(
                    collection_name=self.memory_coll,
                    points_selector=models.FilterSelector(filter=delete_filter),
                ),
            )
            return len(clean_ids)
        except Exception as exc:
            print(f"[Qdrant] Error deleting turn_ids for {user_id}: {exc}")
            return 0

    def get_section_questions(self, parent_id: str) -> List[str]:
        """
        - Function: Retrieves all pre-generated questions for a specific section.
        """
        query_filter = models.Filter(
            must=[
                models.FieldCondition(key="parent_id", match=models.MatchValue(value=parent_id))
            ]
        )
        try:
            records, _ = self.client.scroll(
                collection_name=self.child_coll,
                scroll_filter=query_filter,
                limit=20,
                with_payload=True
            )
            return [r.payload.get("page_content", "") for r in records if r.payload]
        except Exception as e:
            print(f"[!] Qdrant get_section_questions Error: {e}")
            return []

    def delete_source(self, source_name: str) -> None:
        """
        - Function: Deletes all points associated with a specific source file across collections.
        """
        delete_filter = models.Filter(
            must=[
                models.FieldCondition(key="source", match=models.MatchValue(value=source_name))
            ]
        )
        
        for coll in [self.parent_coll, self.child_coll]:
            try:
                self._run_on_targets(
                    f"delete_source:{coll}",
                    lambda cli, c=coll: cli.delete(
                        collection_name=c,
                        points_selector=models.FilterSelector(filter=delete_filter),
                    ),
                )
                print(f"[*] Deleted records for {source_name} from {coll}")
            except Exception as e:
                print(f"[!] Error deleting {source_name} from {coll}: {e}")

    def list_sources(self) -> List[str]:
        """Return sorted distinct document source names from section payloads."""
        try:
            records, _ = self.client.scroll(
                collection_name=self.parent_coll,
                limit=1000,
                with_payload=True,
            )
            return sorted({
                str(record.payload.get("source", "")).strip()
                for record in records
                if record.payload and str(record.payload.get("source", "")).strip()
            })
        except Exception as exc:
            print(f"[!] Qdrant list_sources Error: {exc}")
            return []
