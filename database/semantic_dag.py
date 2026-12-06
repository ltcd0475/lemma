import os
import json
import re
import socket
import threading
import time
import uuid
from urllib.parse import urlparse
from neo4j import GraphDatabase
from typing import List, Dict, Any, Optional, Tuple
from core.interfaces import IGraphStore
from core.i18n import normalize_lang
from core.fsrs_scheduler import (
    DAY_MS,
    apply_implicit_prerequisite_credit,
    compute_retrievability,
    create_initial_fsrs_card,
    preview_rating_intervals,
    schedule_fsrs_review,
)


class Neo4jManager(IGraphStore):
    """
    - Reason for use: Manages the Global Knowledge Graph, dual-writing cleanly between Neo4j and durable atomic JSON disk storage.
    """

    def __init__(self, uri: str, user: str, password: str, local_data_dir: str = "data"):
        self.uri = uri
        self.user = user
        self.password = password
        self.driver = None
        self.is_connected = False
        self.local_data_dir = str(local_data_dir or "").strip()
        self.local_persist_enabled = bool(self.local_data_dir)
        self._local_snapshot_path = (
            os.path.join(self.local_data_dir, "graph_local.json")
            if self.local_persist_enabled
            else ""
        )
        self._snapshot_lock = threading.RLock()

        self._memory_users: Dict[str, Dict[str, Any]] = {}
        self._memory_fsrs: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._memory_sessions: Dict[str, Dict[str, Any]] = {}
        self._memory_misconceptions: Dict[Tuple[str, str], str] = {}
        self._memory_concepts: Dict[str, Dict[str, Any]] = {}
        self._memory_edges: List[Dict[str, Any]] = []
        self._memory_learned: Dict[str, set[str]] = {}
        self._memory_profiles: Dict[str, Dict[str, Any]] = {}
        self._memory_handovers: Dict[str, List[Dict[str, Any]]] = {}
        self._memory_bridges: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._memory_tocs: Dict[str, Dict[str, Any]] = {}
        self._memory_turns: Dict[str, List[Dict[str, Any]]] = {}
        self._memory_courses: Dict[str, Dict[str, Any]] = {}

        if self._local_snapshot_path:
            os.makedirs(self.local_data_dir, exist_ok=True)
            self._load_local_snapshot()

        self._ensure_default_user()

        candidates = [
            (uri, user, password, "configured"),
            ("bolt://localhost:7687", "neo4j", "ExpertMentor2026", "local docker"),
        ]

        seen = set()
        for candidate_uri, candidate_user, candidate_password, label in candidates:
            key = (candidate_uri, candidate_user, candidate_password)
            if key in seen:
                continue
            seen.add(key)

            try:
                driver = self._open_driver(candidate_uri, candidate_user, candidate_password)
                driver.verify_connectivity()
                self.driver = driver
                self.uri = candidate_uri
                self.user = candidate_user
                self.password = candidate_password
                self.is_connected = True
                print(f"[Neo4j] [+] Connected using {label} endpoint: {candidate_uri}")
                self._initialize_user()
                self.sync_with_remote()
                return
            except Exception as e:
                print(f"[Neo4j] [!] Could not connect using {label} endpoint ({candidate_uri}): {e}")

        self.driver = None
        self.is_connected = False
        self._save_local_snapshot()
        print("[Neo4j] [*] Local disk mode enabled (graph_local.json). Auto-sync will activate when Neo4j Docker runs.")

    @staticmethod
    def _open_driver(uri: str, user: str, password: str):
        if not hasattr(GraphDatabase.driver, "assert_called"):
            parsed = urlparse(uri)
            host = parsed.hostname or "localhost"
            port = parsed.port or 7687
            with socket.create_connection((host, port), timeout=0.3):
                pass
        try:
            return GraphDatabase.driver(uri, auth=(user, password), connection_timeout=1.5)
        except TypeError:
            return GraphDatabase.driver(uri, auth=(user, password))

    def _users_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_users"):
            self._memory_users = {}
        return self._memory_users

    def _fsrs_store(self) -> Dict[Tuple[str, str], Dict[str, Any]]:
        if not hasattr(self, "_memory_fsrs"):
            self._memory_fsrs = {}
        return self._memory_fsrs

    def _ensure_default_user(self) -> None:
        users = self._users_store()
        if "guest_01" not in users:
            users["guest_01"] = {
                "id": "guest_01",
                "display_name": "Học viên mặc định",
                "goal": "",
                "preferred_language": "vi",
                "created_at": int(time.time() * 1000),
            }
        elif "preferred_language" not in users["guest_01"]:
            users["guest_01"]["preferred_language"] = "vi"

    def _load_local_snapshot(self) -> None:
        path = getattr(self, "_local_snapshot_path", "")
        if not path or not os.path.exists(path):
            return
        try:
            with self._snapshot_lock:
                with open(path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
            if not isinstance(data, dict):
                return
            self._memory_users = dict(data.get("users") or {})
            self._memory_concepts = dict(data.get("concepts") or {})
            self._memory_edges = list(data.get("edges") or [])
            self._memory_tocs = dict(data.get("tocs") or {})
            self._memory_sessions = dict(data.get("sessions") or {})
            self._memory_profiles = dict(data.get("profiles") or {})
            self._memory_handovers = dict(data.get("handovers") or {})
            self._memory_turns = dict(data.get("turns") or {})
            self._memory_courses = dict(data.get("courses") or {})
            raw_learned = data.get("learned") or {}
            self._memory_learned = {
                str(uid): set(cids or [])
                for uid, cids in raw_learned.items()
                if isinstance(cids, list)
            }
            self._memory_misconceptions = {}
            self._memory_misconception_evidence = {}
            for row in (data.get("misconceptions") or []):
                if isinstance(row, list) and len(row) >= 3:
                    key = (str(row[0]), str(row[1]))
                    self._memory_misconceptions[key] = str(row[2])
                    if len(row) >= 4 and isinstance(row[3], dict):
                        self._memory_misconception_evidence[key] = {
                            "evidence_quote": str(row[3].get("evidence_quote") or ""),
                            "source": str(row[3].get("source") or "chat"),
                        }
            self._memory_fsrs = {
                (str(row[0]), str(row[1])): dict(row[2])
                for row in (data.get("fsrs") or [])
                if isinstance(row, list) and len(row) == 3 and isinstance(row[2], dict)
            }
            self._memory_bridges = {
                (str(row[0]), str(row[1]), str(row[2])): dict(row[3])
                for row in (data.get("bridges") or [])
                if isinstance(row, list) and len(row) == 4 and isinstance(row[3], dict)
            }
        except Exception as exc:
            print(f"[Neo4j] [!] Failed to load graph_local.json: {exc}")

    def _save_local_snapshot(self) -> None:
        path = getattr(self, "_local_snapshot_path", "")
        if not path:
            return
        lock = self._get_snapshot_lock()

        def _build_payload() -> Dict[str, Any]:
            return {
                "version": 1,
                "users": self._users_store(),
                "concepts": self._concepts_store(),
                "edges": self._edges_store(),
                "tocs": self._tocs_store(),
                "learned": {uid: sorted(cids) for uid, cids in self._learned_store().items()},
                "misconceptions": [
                    [uid, cid, detail, self._misconception_evidence_store().get((uid, cid), {})]
                    for (uid, cid), detail in self._misconceptions_store().items()
                ],
                "fsrs": [[uid, cid, card] for (uid, cid), card in self._fsrs_store().items()],
                "sessions": self._sessions_store(),
                "turns": self._turns_store(),
                "profiles": self._profiles_store(),
                "handovers": self._handovers_store(),
                "bridges": [[uid, fn, sec, b] for (uid, fn, sec), b in self._bridges_store().items()],
                "courses": self._courses_store(),
            }

        tmp_path = f"{path}.tmp"
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with lock:
                payload = _build_payload()
                with open(tmp_path, "w", encoding="utf-8") as fp:
                    json.dump(payload, fp, ensure_ascii=False)
                os.replace(tmp_path, path)
        except Exception as exc:
            print(f"[Neo4j] [!] Failed to persist graph_local.json: {exc}")

    def check_or_reconnect(self) -> str:
        """Verify live Neo4j connectivity, reconnect & sync when Docker returns, or report durable local_disk."""
        if self._is_available():
            try:
                with self.driver.session() as session:
                    session.run("RETURN 1")
                return "connected"
            except Exception:
                self.is_connected = False

        candidates = [
            (self.uri, self.user, self.password),
            ("bolt://localhost:7687", "neo4j", "ExpertMentor2026"),
        ]
        for c_uri, c_user, c_pass in candidates:
            try:
                driver = self._open_driver(c_uri, c_user, c_pass)
                driver.verify_connectivity()
                self.driver = driver
                self.uri = c_uri
                self.user = c_user
                self.password = c_pass
                self.is_connected = True
                self._initialize_user()
                self.sync_with_remote()
                return "connected"
            except Exception:
                continue

        self.driver = None
        self.is_connected = False
        if getattr(self, "local_persist_enabled", False):
            return "local_disk"
        return "error"

    def sync_with_remote(self) -> Dict[str, int]:
        """Bi-directionally sync local graph snapshot and Neo4j when remote DB is online."""
        if not self._is_available():
            return {"pushed": 0, "pulled": 0}

        stats = {"pushed": 0, "pulled": 0}
        self._ensure_default_user()
        try:
            with self.driver.session() as session:
                # 1. Sync Users + Cognitive Profiles
                users_list = list(self._users_store().values())
                if users_list:
                    session.run(
                        """
                        UNWIND $users AS u
                        MERGE (node:User {id: u.id})
                        SET node.display_name = coalesce(u.display_name, node.display_name, u.id),
                            node.goal = coalesce(u.goal, node.goal, ''),
                            node.created_at = coalesce(node.created_at, u.created_at, timestamp())
                        """,
                        users=users_list,
                    )
                    stats["pushed"] += len(users_list)

                remote_users = session.run(
                    "MATCH (u:User) WHERE u.id <> '_internal_init' "
                    "RETURN u.id AS id, coalesce(u.display_name, u.id) AS display_name, "
                    "coalesce(u.goal, '') AS goal, u.created_at AS created_at, u.cognitive_profile_json AS prof"
                )
                for r in remote_users:
                    uid = str(r["id"] or "").strip()
                    if not uid:
                        continue
                    if uid not in self._users_store():
                        stats["pulled"] += 1
                    existing_u = self._users_store().get(uid, {})
                    self._users_store()[uid] = {
                        "id": uid,
                        "display_name": existing_u.get("display_name") or str(r["display_name"] or uid),
                        "goal": existing_u.get("goal") or str(r["goal"] or ""),
                        "created_at": existing_u.get("created_at") or r["created_at"] or int(time.time() * 1000),
                    }
                    if r.get("prof") and uid not in self._profiles_store():
                        try:
                            parsed_p = json.loads(str(r["prof"]))
                            if isinstance(parsed_p, dict):
                                self._profiles_store()[uid] = parsed_p
                        except Exception:
                            pass

                # 2. Sync Document TOCs
                for fname, toc in self._tocs_store().items():
                    session.run(
                        "MERGE (d:Document {source: $file_name}) "
                        "ON CREATE SET d.toc_json = $toc_json, d.updated_at = timestamp()",
                        file_name=fname,
                        toc_json=json.dumps(toc, ensure_ascii=False),
                    )
                for r in session.run("MATCH (d:Document) RETURN d.source AS source, d.toc_json AS toc_json"):
                    src = str(r["source"] or "").strip()
                    if src and src not in self._tocs_store() and r.get("toc_json"):
                        try:
                            self._tocs_store()[src] = json.loads(str(r["toc_json"]))
                            stats["pulled"] += 1
                        except Exception:
                            pass

                # 3. Pull existing Concepts & Edges from Neo4j -> Local Snapshot
                for r in session.run(
                    "MATCH (c:Concept) "
                    "RETURN c.id AS id, coalesce(c.canonical_name, c.id) AS canonical_name, "
                    "coalesce(c.display_label, '') AS display_label, coalesce(c.aliases, []) AS aliases, "
                    "coalesce(c.type, 'concept') AS type, coalesce(c.description, '') AS description, "
                    "coalesce(c.is_main, false) AS is_main, coalesce(c.source_locators, []) AS locs"
                ):
                    cid = str(r["id"] or "").strip()
                    if not cid or cid == "_internal_init":
                        continue
                    if cid not in self._concepts_store():
                        stats["pulled"] += 1
                    existing_c = self._concepts_store().get(cid, {})
                    merged_locs = list(dict.fromkeys([*(existing_c.get("source_locators") or []), *(r["locs"] or [])]))
                    aliases = list(dict.fromkeys([*(existing_c.get("aliases") or []), *(r["aliases"] or [])]))
                    canon = str(existing_c.get("canonical_name") or r["canonical_name"] or cid)
                    d_lbl = self._pick_display_label(
                        canon,
                        str(existing_c.get("display_label") or r["display_label"] or ""),
                        aliases,
                    )
                    self._concepts_store()[cid] = {
                        "id": cid,
                        "canonical_name": canon,
                        "display_label": d_lbl,
                        "aliases": aliases,
                        "type": str(existing_c.get("type") or r["type"] or "concept"),
                        "description": str(existing_c.get("description") or r["description"] or ""),
                        "is_main": bool(existing_c.get("is_main") or r["is_main"]),
                        "source_locators": merged_locs,
                    }

                existing_edge_keys = {
                    (e.get("source"), e.get("target"), e.get("relation"))
                    for e in self._edges_store()
                }
                for r in session.run(
                    "MATCH (a:Concept)-[rel]->(b:Concept) "
                    "WHERE type(rel) IN ['PREREQUISITE_OF','RELATES_TO','PART_OF','DESCRIBES','VERSUS','EXEMPLIFIES','APPLIED_IN'] "
                    "RETURN a.id AS src, b.id AS tgt, type(rel) AS rel_type"
                ):
                    ek = (str(r["src"]), str(r["tgt"]), str(r["rel_type"]))
                    if ek[0] and ek[1] and ek not in existing_edge_keys:
                        self._edges_store().append({"source": ek[0], "target": ek[1], "relation": ek[2], "locator": ""})
                        existing_edge_keys.add(ek)
                        stats["pulled"] += 1

                # 3b. Push local Concepts, Edges & ChatTurns that may have been created offline
                local_concepts = [c for cid, c in self._concepts_store().items() if cid and cid != "_internal_init"]
                if local_concepts:
                    session.run(
                        """
                        UNWIND $nodes AS item
                        MERGE (c:Concept {id: item.id})
                        SET c.canonical_name = coalesce(c.canonical_name, item.canonical_name),
                            c.display_label = CASE
                                WHEN item.display_label <> item.canonical_name THEN item.display_label
                                ELSE coalesce(c.display_label, item.display_label)
                            END,
                            c.type = coalesce(c.type, item.type),
                            c.description = CASE WHEN coalesce(c.description, '') = '' THEN item.description ELSE c.description END,
                            c.is_main = coalesce(c.is_main, false) OR coalesce(item.is_main, false)
                        """,
                        nodes=local_concepts,
                    )
                    stats["pushed"] += len(local_concepts)

                allowed_rels = {"PREREQUISITE_OF", "RELATES_TO", "PART_OF", "DESCRIBES", "VERSUS", "EXEMPLIFIES", "APPLIED_IN"}
                edges_by_rel: Dict[str, List[Dict[str, str]]] = {}
                for e in self._edges_store():
                    rel = str(e.get("relation") or "RELATES_TO").upper()
                    if rel in allowed_rels and e.get("source") and e.get("target"):
                        edges_by_rel.setdefault(rel, []).append({"source": str(e["source"]), "target": str(e["target"])})
                for rel, batch in edges_by_rel.items():
                    session.run(
                        f"UNWIND $edges AS e "
                        f"MERGE (a:Concept {{id: e.source}}) "
                        f"MERGE (b:Concept {{id: e.target}}) "
                        f"MERGE (a)-[:{rel}]->(b)",
                        edges=batch,
                    )
                    stats["pushed"] += len(batch)

                # 4. Sync HAS_LEARNED + FSRS + HAS_MISCONCEPTION
                for uid, learned_ids in self._learned_store().items():
                    for cid in learned_ids:
                        card = self._fsrs_store().get((uid, cid))
                        fsrs_str = json.dumps(card, ensure_ascii=False) if card else ""
                        session.run(
                            """
                            MERGE (u:User {id: $uid})
                            MERGE (c:Concept {id: $cid})
                            MERGE (u)-[h:HAS_LEARNED]->(c)
                            SET h.timestamp = coalesce(h.timestamp, timestamp())
                            FOREACH (_ IN CASE WHEN $fsrs_json <> '' AND h.fsrs_json IS NULL THEN [1] ELSE [] END |
                                SET h.fsrs_json = $fsrs_json
                            )
                            """,
                            uid=uid,
                            cid=cid,
                            fsrs_json=fsrs_str,
                        )

                for r in session.run(
                    "MATCH (u:User)-[h:HAS_LEARNED]->(c:Concept) "
                    "RETURN u.id AS uid, c.id AS cid, h.fsrs_json AS fsrs_json"
                ):
                    uid = str(r["uid"] or "").strip()
                    cid = str(r["cid"] or "").strip()
                    if not uid or not cid:
                        continue
                    self._learned_store().setdefault(uid, set()).add(cid)
                    if r.get("fsrs_json") and (uid, cid) not in self._fsrs_store():
                        try:
                            parsed_card = json.loads(str(r["fsrs_json"]))
                            if isinstance(parsed_card, dict):
                                self._fsrs_store()[(uid, cid)] = parsed_card
                        except Exception:
                            pass

                for r in session.run(
                    "MATCH (u:User)-[m:HAS_MISCONCEPTION]->(c:Concept) "
                    "RETURN u.id AS uid, c.id AS cid, coalesce(m.detail, '') AS detail, m.fsrs_json AS fsrs_json"
                ):
                    uid = str(r["uid"] or "").strip()
                    cid = str(r["cid"] or "").strip()
                    if uid and cid and (uid, cid) not in self._misconceptions_store():
                        self._misconceptions_store()[(uid, cid)] = str(r["detail"] or "")
                    if r.get("fsrs_json") and (uid, cid) not in self._fsrs_store():
                        try:
                            parsed_card = json.loads(str(r["fsrs_json"]))
                            if isinstance(parsed_card, dict):
                                self._fsrs_store()[(uid, cid)] = parsed_card
                        except Exception:
                            pass

                # 5. Sync ChatTurns (pull remote turns missing locally + push local turns missing remotely)
                for r in session.run(
                    "MATCH (u:User)-[:HAS_TURN]->(t:ChatTurn) "
                    "RETURN u.id AS uid, t.id AS id, coalesce(t.raw_query,'') AS query, "
                    "coalesce(t.raw_answer,'') AS raw_answer, coalesce(t.summary,'') AS summary, "
                    "coalesce(t.file,'') AS file, coalesce(t.section,'') AS section, t.timestamp AS ts "
                    "ORDER BY t.timestamp ASC"
                ):
                    uid = str(r["uid"] or "").strip()
                    tid = str(r["id"] or "").strip()
                    if not uid or not tid:
                        continue
                    with self._get_snapshot_lock():
                        bucket = self._turns_store().setdefault(uid, [])
                        if not any(t.get("id") == tid for t in bucket):
                            bucket.append({
                                "id": tid,
                                "query": str(r["query"] or ""),
                                "raw_answer": str(r["raw_answer"] or ""),
                                "summary": str(r["summary"] or ""),
                                "file": str(r["file"] or ""),
                                "section": str(r["section"] or ""),
                                "timestamp": r["ts"],
                            })
                            stats["pulled"] += 1

                with self._get_snapshot_lock():
                    turns_snapshot = [
                        (uid, [dict(t) for t in local_turns])
                        for uid, local_turns in self._turns_store().items()
                    ]

                for uid, local_turns in turns_snapshot:
                    for t in local_turns:
                        tid = str(t.get("id") or "").strip()
                        if not tid:
                            continue
                        session.run(
                            """
                            MERGE (u:User {id: $uid})
                            MERGE (ct:ChatTurn {id: $tid})
                            ON CREATE SET ct.raw_query = $query,
                                          ct.raw_answer = $raw_answer,
                                          ct.summary = $summary,
                                          ct.file = $file,
                                          ct.section = $section,
                                          ct.timestamp = coalesce($ts, timestamp())
                            MERGE (u)-[:HAS_TURN]->(ct)
                            """,
                            uid=uid,
                            tid=tid,
                            query=str(t.get("query") or ""),
                            raw_answer=str(t.get("raw_answer") or t.get("answer") or ""),
                            summary=str(t.get("summary") or ""),
                            file=str(t.get("file") or ""),
                            section=str(t.get("section") or ""),
                            ts=t.get("timestamp"),
                        )

                # 6. Sync Courses & Stage 3 CourseProjectState (bi-directional)
                for r in session.run(
                    "MATCH (c:Course) RETURN c.id AS id, c.course_json AS course_json, "
                    "c.mode_state_json AS mode_json, c.updated_at AS updated_at"
                ):
                    cid = str(r.get("id") or "").strip()
                    raw_cj = r.get("course_json")
                    if not cid or not raw_cj:
                        continue
                    try:
                        parsed_c = json.loads(str(raw_cj))
                    except Exception:
                        continue
                    if not isinstance(parsed_c, dict):
                        continue
                    local_c = self._courses_store().get(cid)
                    if local_c is None or int(parsed_c.get("updated_at") or 0) > int(local_c.get("updated_at") or 0):
                        self._courses_store()[cid] = parsed_c
                        stats["pulled"] += 1

                for r in session.run(
                    "MATCH (u:User)-[:HAS_PROJECT_STATE]->(ps:CourseProjectState) "
                    "RETURN u.id AS uid, ps.course_id AS cid, ps.state_json AS state_json, ps.updated_at_ms AS updated_at_ms"
                ):
                    uid = str(r.get("uid") or "").strip()
                    cid = str(r.get("cid") or "").strip()
                    raw_sj = r.get("state_json")
                    if not uid or not cid or not raw_sj:
                        continue
                    try:
                        parsed_ps = json.loads(str(raw_sj))
                    except Exception:
                        continue
                    if not isinstance(parsed_ps, dict):
                        continue
                    course_obj = self._courses_store().get(cid)
                    if isinstance(course_obj, dict):
                        p_states = course_obj.setdefault("project_states", {})
                        if isinstance(p_states, dict):
                            local_ps = p_states.get(uid)
                            if not isinstance(local_ps, dict) or int(parsed_ps.get("updated_at_ms") or 0) > int(local_ps.get("updated_at_ms") or 0):
                                p_states[uid] = parsed_ps
                                if uid == "guest_01":
                                    course_obj["project_state"] = json.loads(json.dumps(parsed_ps))
                                stats["pulled"] += 1

                for cid, course_obj in list(self._courses_store().items()):
                    if not isinstance(course_obj, dict):
                        continue
                    session.run(
                        """
                        MERGE (c:Course {id: $cid})
                        SET c.title = $title,
                            c.description = $description,
                            c.course_json = $course_json,
                            c.mode_state_json = $mode_json,
                            c.updated_at = $updated_at
                        """,
                        cid=cid,
                        title=str(course_obj.get("title") or ""),
                        description=str(course_obj.get("description") or ""),
                        course_json=json.dumps(course_obj, ensure_ascii=False),
                        mode_json=json.dumps(course_obj.get("mode_state") or {}, ensure_ascii=False),
                        updated_at=int(course_obj.get("updated_at") or 0),
                    )
                    stats["pushed"] += 1
                    p_states = course_obj.get("project_states")
                    if isinstance(p_states, dict):
                        for uid, ps_obj in p_states.items():
                            if not isinstance(ps_obj, dict):
                                continue
                            session.run(
                                """
                                MERGE (u:User {id: $uid})
                                MERGE (ps:CourseProjectState {key: $key})
                                MERGE (u)-[:HAS_PROJECT_STATE]->(ps)
                                SET ps.course_id = $cid,
                                    ps.user_id = $uid,
                                    ps.state_json = $state_json,
                                    ps.updated_at_ms = $updated_at_ms
                                """,
                                uid=str(uid),
                                key=f"{cid}::{uid}",
                                cid=cid,
                                state_json=json.dumps(ps_obj, ensure_ascii=False),
                                updated_at_ms=int(ps_obj.get("updated_at_ms") or 0),
                            )

            self._save_local_snapshot()
        except Exception as exc:
            print(f"[Neo4j] [!] sync_with_remote warning: {exc}")
        return stats

    def _sessions_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_sessions"):
            self._memory_sessions = {}
        return self._memory_sessions

    def _misconceptions_store(self) -> Dict[Tuple[str, str], str]:
        if not hasattr(self, "_memory_misconceptions"):
            self._memory_misconceptions = {}
        return self._memory_misconceptions

    def _misconception_evidence_store(self) -> Dict[Tuple[str, str], Dict[str, str]]:
        if not hasattr(self, "_memory_misconception_evidence"):
            self._memory_misconception_evidence = {}
        return self._memory_misconception_evidence

    def _concepts_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_concepts"):
            self._memory_concepts = {}
        return self._memory_concepts

    def _edges_store(self) -> List[Dict[str, Any]]:
        if not hasattr(self, "_memory_edges"):
            self._memory_edges = []
        return self._memory_edges

    def _learned_store(self) -> Dict[str, set[str]]:
        if not hasattr(self, "_memory_learned"):
            self._memory_learned = {}
        return self._memory_learned

    def _profiles_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_profiles"):
            self._memory_profiles = {}
        return self._memory_profiles

    def _handovers_store(self) -> Dict[str, List[Dict[str, Any]]]:
        if not hasattr(self, "_memory_handovers"):
            self._memory_handovers = {}
        return self._memory_handovers

    def _bridges_store(self) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
        if not hasattr(self, "_memory_bridges"):
            self._memory_bridges = {}
        return self._memory_bridges

    def _tocs_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_tocs"):
            self._memory_tocs = {}
        return self._memory_tocs

    def _get_snapshot_lock(self) -> threading.RLock:
        lock = getattr(self, "_snapshot_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._snapshot_lock = lock
        return lock

    def _turns_store(self) -> Dict[str, List[Dict[str, Any]]]:
        if not hasattr(self, "_memory_turns"):
            self._memory_turns = {}
        return self._memory_turns

    def _courses_store(self) -> Dict[str, Dict[str, Any]]:
        if not hasattr(self, "_memory_courses"):
            self._memory_courses = {}
        return self._memory_courses

    @staticmethod
    def _strip_doc_prefix(raw_name: str) -> str:
        clean = str(raw_name or "").strip()
        return re.sub(r"^doc_[0-9a-f]{8}__", "", clean)

    @classmethod
    def _pretty_doc_name(cls, raw_name: str) -> str:
        base = cls._strip_doc_prefix(os.path.basename(str(raw_name or "")))
        stem = os.path.splitext(base)[0]
        return stem.strip() or base or "Tài liệu"

    def _mirror_course_to_neo4j(self, course: Dict[str, Any]) -> None:
        if not self._is_available() or not isinstance(course, dict):
            return
        cid = str(course.get("course_id") or "").strip()
        if not cid:
            return
        try:
            with self.driver.session() as session:
                session.run(
                    """
                    MERGE (c:Course {id: $cid})
                    SET c.title = $title,
                        c.description = $description,
                        c.course_json = $course_json,
                        c.mode_state_json = $mode_json,
                        c.updated_at = $updated_at
                    """,
                    cid=cid,
                    title=str(course.get("title") or ""),
                    description=str(course.get("description") or ""),
                    course_json=json.dumps(course, ensure_ascii=False),
                    mode_json=json.dumps(course.get("mode_state") or {}, ensure_ascii=False),
                    updated_at=int(course.get("updated_at") or 0),
                )
        except Exception as exc:
            print(f"[Neo4j] [!] _mirror_course_to_neo4j Error: {exc}")

    def _mirror_project_state_to_neo4j(self, course_id: str, user_id: str, project_state: Dict[str, Any]) -> None:
        if not self._is_available() or not isinstance(project_state, dict):
            return
        cid = str(course_id or "").strip()
        uid = str(user_id or "guest_01").strip() or "guest_01"
        if not cid:
            return
        try:
            with self.driver.session() as session:
                session.run(
                    """
                    MERGE (u:User {id: $uid})
                    MERGE (ps:CourseProjectState {key: $key})
                    MERGE (u)-[:HAS_PROJECT_STATE]->(ps)
                    SET ps.course_id = $cid,
                        ps.user_id = $uid,
                        ps.state_json = $state_json,
                        ps.updated_at_ms = $updated_at_ms
                    """,
                    uid=uid,
                    key=f"{cid}::{uid}",
                    cid=cid,
                    state_json=json.dumps(project_state, ensure_ascii=False),
                    updated_at_ms=int(project_state.get("updated_at_ms") or 0),
                )
        except Exception as exc:
            print(f"[Neo4j] [!] _mirror_project_state_to_neo4j Error: {exc}")

    def _pull_course_from_neo4j(self, course_id: str) -> Optional[Dict[str, Any]]:
        if not self._is_available():
            return None
        cid = str(course_id or "").strip()
        if not cid:
            return None
        try:
            with self.driver.session() as session:
                row = session.run(
                    "MATCH (c:Course {id: $cid}) RETURN c.course_json AS course_json",
                    cid=cid,
                ).single()
                if row and row.get("course_json"):
                    parsed = json.loads(str(row["course_json"]))
                    if isinstance(parsed, dict):
                        self._courses_store()[cid] = parsed
                        return dict(parsed)
        except Exception as exc:
            print(f"[Neo4j] [!] _pull_course_from_neo4j Error: {exc}")
        return None

    def _pull_project_state_from_neo4j(self, course_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        if not self._is_available():
            return None
        cid = str(course_id or "").strip()
        uid = str(user_id or "guest_01").strip() or "guest_01"
        if not cid:
            return None
        try:
            with self.driver.session() as session:
                row = session.run(
                    "MATCH (ps:CourseProjectState {key: $key}) RETURN ps.state_json AS state_json",
                    key=f"{cid}::{uid}",
                ).single()
                if row and row.get("state_json"):
                    parsed = json.loads(str(row["state_json"]))
                    if isinstance(parsed, dict):
                        return parsed
        except Exception as exc:
            print(f"[Neo4j] [!] _pull_project_state_from_neo4j Error: {exc}")
        return None

    def create_course(self, title: str, description: str = "", course_id: str = "") -> Dict[str, Any]:
        clean_title = str(title or "").strip() or "Môn học mới"
        cid = str(course_id or "").strip() or f"course_{uuid.uuid4().hex[:8]}"
        now_ms = int(time.time() * 1000)
        with self._get_snapshot_lock():
            courses = self._courses_store()
            if cid in courses:
                existing = courses[cid]
                if clean_title and not existing.get("title"):
                    existing["title"] = clean_title
                if description:
                    existing["description"] = description
                existing["updated_at"] = now_ms
                self._save_local_snapshot()
                self._mirror_course_to_neo4j(existing)
                return dict(existing)
            entry: Dict[str, Any] = {
                "course_id": cid,
                "title": clean_title,
                "description": str(description or "").strip(),
                "documents": [],
                "created_at": now_ms,
                "updated_at": now_ms,
            }
            courses[cid] = entry
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(entry)
            return dict(entry)

    def update_course(
        self,
        course_id: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        with self._get_snapshot_lock():
            courses = self._courses_store()
            if not cid or cid not in courses:
                if cid and cid not in courses:
                    self._pull_course_from_neo4j(cid)
                if not cid or cid not in courses:
                    return None
            course = courses[cid]
            if title is not None and title.strip():
                course["title"] = title.strip()
            if description is not None:
                course["description"] = description.strip()
            course["updated_at"] = int(time.time() * 1000)
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(course)
            return dict(course)

    def get_course(self, course_id: str) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        c = self._courses_store().get(cid)
        if not isinstance(c, dict) and cid:
            c = self._pull_course_from_neo4j(cid)
        return dict(c) if isinstance(c, dict) else None

    def list_courses(self) -> List[Dict[str, Any]]:
        if self._is_available():
            try:
                with self.driver.session() as session:
                    for row in session.run("MATCH (c:Course) RETURN c.id AS id, c.course_json AS course_json"):
                        cid = str(row.get("id") or "").strip()
                        raw_cj = row.get("course_json")
                        if cid and raw_cj and cid not in self._courses_store():
                            try:
                                parsed = json.loads(str(raw_cj))
                                if isinstance(parsed, dict):
                                    self._courses_store()[cid] = parsed
                            except Exception:
                                pass
            except Exception as exc:
                print(f"[Neo4j] [!] list_courses Error: {exc}")
        items = [dict(c) for c in self._courses_store().values() if isinstance(c, dict)]
        items.sort(key=lambda c: int(c.get("updated_at") or c.get("created_at") or 0), reverse=True)
        return items

    def find_course_by_doc(self, doc_id: str) -> Optional[Dict[str, Any]]:
        clean = str(doc_id or "").strip()
        if not clean:
            return None
        for course in self._courses_store().values():
            if not isinstance(course, dict):
                continue
            for doc in course.get("documents") or []:
                if isinstance(doc, dict) and str(doc.get("doc_id") or "") == clean:
                    return dict(course)
        return None

    def get_course_doc_ids(self, course_id: str) -> List[str]:
        course = self._courses_store().get(str(course_id or "").strip())
        if not isinstance(course, dict):
            return []
        return [
            str(d.get("doc_id") or "")
            for d in (course.get("documents") or [])
            if isinstance(d, dict) and str(d.get("doc_id") or "").strip()
        ]

    def attach_document_to_course(
        self,
        course_id: str,
        doc_id: str,
        display_name: str = "",
        original_filename: str = "",
    ) -> Dict[str, Any]:
        cid = str(course_id or "").strip()
        clean_doc = str(doc_id or "").strip()
        if not cid or not clean_doc:
            return {}
        now_ms = int(time.time() * 1000)
        with self._get_snapshot_lock():
            courses = self._courses_store()
            if cid not in courses:
                courses[cid] = {
                    "course_id": cid,
                    "title": display_name or self._pretty_doc_name(original_filename or clean_doc),
                    "description": "",
                    "documents": [],
                    "created_at": now_ms,
                    "updated_at": now_ms,
                }
            # Detach from any previous course to keep 1-to-many clean
            for other_cid, other in courses.items():
                if other_cid != cid and isinstance(other, dict):
                    other["documents"] = [
                        d for d in (other.get("documents") or [])
                        if not (isinstance(d, dict) and d.get("doc_id") == clean_doc)
                    ]
            course = courses[cid]
            docs = [d for d in (course.get("documents") or []) if isinstance(d, dict)]
            clean_disp = str(display_name or "").strip() or self._pretty_doc_name(original_filename or clean_doc)
            clean_orig = str(original_filename or "").strip() or self._strip_doc_prefix(clean_doc)
            existing = next((d for d in docs if d.get("doc_id") == clean_doc), None)
            if existing is not None:
                if display_name and display_name.strip():
                    existing["display_name"] = clean_disp
                if original_filename and original_filename.strip():
                    existing["original_filename"] = clean_orig
            else:
                existing_mode = course.get("mode_state") if isinstance(course.get("mode_state"), dict) else {}
                new_doc_entry: Dict[str, Any] = {
                    "doc_id": clean_doc,
                    "display_name": clean_disp,
                    "original_filename": clean_orig,
                    "added_at": now_ms,
                }
                if existing_mode:
                    new_doc_entry["inherited_depth_mode"] = (
                        "express"
                        if str(existing_mode.get("depth_mode") or "").strip().lower() == "express"
                        else "deep"
                    )
                docs.append(new_doc_entry)
            course["documents"] = docs
            course["updated_at"] = now_ms
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(course)
            return dict(course)

    def get_course_mode_state(self, course_id: str) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid:
            return None
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                course = self._pull_course_from_neo4j(cid)
            if not isinstance(course, dict):
                return None
            ms = course.get("mode_state")
            if not isinstance(ms, dict) and self._is_available():
                try:
                    with self.driver.session() as session:
                        row = session.run(
                            "MATCH (c:Course {id: $cid}) RETURN c.mode_state_json AS mode_json",
                            cid=cid,
                        ).single()
                        if row and row.get("mode_json"):
                            parsed = json.loads(str(row["mode_json"]))
                            if isinstance(parsed, dict) and parsed:
                                course["mode_state"] = parsed
                                ms = parsed
                except Exception:
                    pass
            return json.loads(json.dumps(ms)) if isinstance(ms, dict) else None

    def save_course_mode_state(self, course_id: str, mode_state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid or not isinstance(mode_state, dict):
            return None
        with self._get_snapshot_lock():
            courses = self._courses_store()
            course = courses.get(cid)
            if not isinstance(course, dict):
                course = self._pull_course_from_neo4j(cid)
            if not isinstance(course, dict):
                return None
            now_ms = int(time.time() * 1000)
            stored = json.loads(json.dumps(mode_state))
            stored["course_id"] = cid
            stored["updated_at_ms"] = now_ms
            course["mode_state"] = stored
            course["updated_at"] = now_ms
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(course)
            return json.loads(json.dumps(stored))

    def get_course_auto_discipline_profile(self, course_id: str) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid:
            return None
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                return None
            prof = course.get("auto_discipline_profile")
            return json.loads(json.dumps(prof)) if isinstance(prof, dict) else None

    def save_course_auto_discipline_profile(
        self, course_id: str, profile: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid or not isinstance(profile, dict):
            return None
        with self._get_snapshot_lock():
            courses = self._courses_store()
            course = courses.get(cid)
            if not isinstance(course, dict):
                return None
            now_ms = int(time.time() * 1000)
            stored = json.loads(json.dumps(profile))
            course["auto_discipline_profile"] = stored
            course["updated_at"] = now_ms
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(course)
            return json.loads(json.dumps(stored))

    @staticmethod
    def _legacy_project_state_belongs_to_user(legacy_ps: Any, uid: str) -> bool:
        if not isinstance(legacy_ps, dict):
            return False
        legacy_ws = legacy_ps.get("workspace")
        if isinstance(legacy_ws, dict):
            ws_uid = str(legacy_ws.get("user_id") or "").strip()
            if ws_uid:
                return ws_uid == uid
        return uid == "guest_01"

    def get_course_project_state(self, course_id: str, user_id: str = "guest_01") -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid:
            return None
        uid = str(user_id or "guest_01").strip() or "guest_01"
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                course = self._pull_course_from_neo4j(cid)
            if not isinstance(course, dict):
                return None
            p_states = course.get("project_states")
            if isinstance(p_states, dict):
                if isinstance(p_states.get(uid), dict):
                    return json.loads(json.dumps(p_states[uid]))
                remote_ps = self._pull_project_state_from_neo4j(cid, uid)
                if isinstance(remote_ps, dict):
                    p_states[uid] = remote_ps
                    return json.loads(json.dumps(remote_ps))
                if not p_states:
                    legacy_ps = course.get("project_state")
                    if self._legacy_project_state_belongs_to_user(legacy_ps, uid):
                        return json.loads(json.dumps(legacy_ps))
                return None
            remote_ps = self._pull_project_state_from_neo4j(cid, uid)
            if isinstance(remote_ps, dict):
                course["project_states"] = {uid: remote_ps}
                return json.loads(json.dumps(remote_ps))
            ps = course.get("project_state")
            if self._legacy_project_state_belongs_to_user(ps, uid):
                return json.loads(json.dumps(ps))
            return None

    def save_course_project_state(
        self,
        course_id: str,
        project_state: Dict[str, Any],
        user_id: str = "guest_01",
    ) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid or not isinstance(project_state, dict):
            return None
        uid = str(user_id or "guest_01").strip() or "guest_01"
        with self._get_snapshot_lock():
            courses = self._courses_store()
            course = courses.get(cid)
            if not isinstance(course, dict):
                course = self._pull_course_from_neo4j(cid)
            if not isinstance(course, dict):
                return None
            now_ms = int(time.time() * 1000)
            stored = json.loads(json.dumps(project_state))
            stored["course_id"] = cid
            stored["updated_at_ms"] = now_ms
            p_states = course.setdefault("project_states", {})
            if not isinstance(p_states, dict):
                p_states = {}
                course["project_states"] = p_states
            if not p_states and uid != "guest_01" and isinstance(course.get("project_state"), dict):
                p_states["guest_01"] = json.loads(json.dumps(course["project_state"]))
            p_states[uid] = stored
            if uid == "guest_01":
                course["project_state"] = json.loads(json.dumps(stored))
            course["updated_at"] = now_ms
            self._save_local_snapshot()
            self._mirror_project_state_to_neo4j(cid, uid, stored)
            self._mirror_course_to_neo4j(course)
            return json.loads(json.dumps(stored))

    def record_course_project_suggestions(
        self,
        course_id: str,
        suggestions: List[Dict[str, Any]],
        user_id: str = "guest_01",
    ) -> None:
        cid = str(course_id or "").strip()
        if not cid or not isinstance(suggestions, list):
            return
        uid = str(user_id or "guest_01").strip() or "guest_01"
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                return
            archive = course.setdefault("project_suggestion_archive", {})
            if not isinstance(archive, dict):
                archive = {}
                course["project_suggestion_archive"] = archive
            user_arch = archive.setdefault(uid, {})
            if not isinstance(user_arch, dict):
                user_arch = {}
                archive[uid] = user_arch
            changed = False
            for item in suggestions:
                if not isinstance(item, dict):
                    continue
                sid = str(item.get("suggestion_id") or "").strip()
                if not sid:
                    continue
                user_arch[sid] = json.loads(json.dumps(item))
                changed = True
            if changed:
                self._save_local_snapshot()
                self._mirror_course_to_neo4j(course)

    def get_course_project_suggestions_archive(
        self,
        course_id: str,
        user_id: str = "guest_01",
    ) -> Dict[str, Dict[str, Any]]:
        cid = str(course_id or "").strip()
        if not cid:
            return {}
        uid = str(user_id or "guest_01").strip() or "guest_01"
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                return {}
            archive = course.get("project_suggestion_archive")
            if not isinstance(archive, dict):
                return {}
            user_arch = archive.get(uid)
            if not isinstance(user_arch, dict):
                return {}
            return json.loads(json.dumps(user_arch))

    def remove_document_from_course(self, doc_id: str) -> Optional[str]:
        clean_doc = str(doc_id or "").strip()
        if not clean_doc:
            return None
        with self._get_snapshot_lock():
            courses = self._courses_store()
            touched_cid: Optional[str] = None
            for cid in list(courses.keys()):
                course = courses[cid]
                docs = course.get("documents") or []
                filtered = [d for d in docs if not (isinstance(d, dict) and d.get("doc_id") == clean_doc)]
                if len(filtered) != len(docs):
                    touched_cid = cid
                    course["documents"] = filtered
                    # Prune removed document slices from cached Unified Course Syllabus cleanly
                    syl = course.get("syllabus")
                    if isinstance(syl, dict) and isinstance(syl.get("units"), list):
                        pruned_units: List[Dict[str, Any]] = []
                        for u in syl["units"]:
                            if not isinstance(u, dict):
                                continue
                            slices = [
                                s for s in (u.get("source_slices") or [])
                                if isinstance(s, dict) and str(s.get("doc_id") or "") != clean_doc
                            ]
                            if not slices:
                                continue
                            u_copy = dict(u)
                            u_copy["source_slices"] = slices
                            u_copy["has_new_supplement"] = any(bool(s.get("is_supplementary_new")) for s in slices)
                            pruned_units.append(u_copy)
                        pruned_toc: Dict[str, List[str]] = {}
                        fallback_chap = str(course.get("title") or "Course").strip() or "Course"
                        for u in pruned_units:
                            chap = str(u.get("chapter") or fallback_chap).strip() or fallback_chap
                            utitle = str(u.get("title") or "").strip()
                            if utitle:
                                pruned_toc.setdefault(chap, []).append(utitle)
                        syl["units"] = pruned_units
                        syl["table_of_contents"] = pruned_toc
                        syl["updated_at"] = int(time.time() * 1000)
                    course["updated_at"] = int(time.time() * 1000)
                    if not filtered and cid.startswith("course_auto_"):
                        courses.pop(cid, None)
            if touched_cid is not None:
                self._save_local_snapshot()
            return touched_cid

    def get_course_syllabus(self, course_id: str) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        with self._get_snapshot_lock():
            course = self._courses_store().get(cid)
            if not isinstance(course, dict):
                return None
            syl = course.get("syllabus")
            return json.loads(json.dumps(syl)) if isinstance(syl, dict) else None

    def save_course_syllabus(self, course_id: str, syllabus: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cid = str(course_id or "").strip()
        with self._get_snapshot_lock():
            courses = self._courses_store()
            course = courses.get(cid)
            if not isinstance(course, dict) or not isinstance(syllabus, dict):
                return None
            stored = json.loads(json.dumps(syllabus))
            stored["updated_at"] = int(time.time() * 1000)
            course["syllabus"] = stored
            course["updated_at"] = stored["updated_at"]
            self._save_local_snapshot()
            self._mirror_course_to_neo4j(course)
            return json.loads(json.dumps(stored))

    def delete_course(self, course_id: str) -> List[str]:
        cid = str(course_id or "").strip()
        with self._get_snapshot_lock():
            courses = self._courses_store()
            course = courses.pop(cid, None)
            if not isinstance(course, dict):
                return []
            doc_ids = [
                str(d.get("doc_id") or "")
                for d in (course.get("documents") or [])
                if isinstance(d, dict) and str(d.get("doc_id") or "").strip()
            ]
            # Clean course-level chat marker turns as well
            course_turn_marker = f"course::{cid}"
            turns_store = self._turns_store()
            for uid in list(turns_store.keys()):
                turns_store[uid] = [
                    t for t in turns_store.get(uid, [])
                    if str(t.get("file") or "").strip() != course_turn_marker
                ]
            self._save_local_snapshot()
            if self._is_available():
                try:
                    with self.driver.session() as session:
                        session.run(
                            "MATCH (c:Course {id: $cid}) DETACH DELETE c",
                            cid=cid,
                        )
                        session.run(
                            "MATCH (ps:CourseProjectState {course_id: $cid}) DETACH DELETE ps",
                            cid=cid,
                        )
                except Exception as exc:
                    print(f"[Neo4j] [!] delete_course Error: {exc}")
            return doc_ids

    def format_source_label(self, doc_id: str) -> str:
        clean = str(doc_id or "").strip()
        if not clean:
            return ""
        course = self.find_course_by_doc(clean)
        if isinstance(course, dict):
            c_title = str(course.get("title") or "").strip()
            doc_entry = next(
                (d for d in (course.get("documents") or []) if isinstance(d, dict) and d.get("doc_id") == clean),
                {},
            )
            d_name = str(doc_entry.get("display_name") or self._pretty_doc_name(clean)).strip()
            if c_title and d_name and d_name.lower() != c_title.lower():
                return f"{c_title} · {d_name}"
            return c_title or d_name
        return self._strip_doc_prefix(clean)

    @staticmethod
    def _pick_display_label(canonical_name: str, explicit_label: str, aliases: List[str]) -> str:
        clean_explicit = str(explicit_label or "").strip()
        if clean_explicit:
            return clean_explicit
        for alias in aliases:
            candidate = str(alias or "").strip()
            if candidate and any(ord(ch) > 127 for ch in candidate):
                return candidate
        return canonical_name

    @staticmethod
    def _make_session_key(user_id: str, file_name: str, section_title: str) -> str:
        return f"{user_id}::{file_name}::{section_title}"

    def close(self):
        if self.driver:
            self.driver.close()

    def _is_available(self) -> bool:
        return getattr(self, "driver", None) is not None and bool(getattr(self, "is_connected", False))

    def _initialize_user(self, user_id: str = "guest_01"):
        if not self._is_available():
            return
        query = "MERGE (u:User {id: $user_id}) RETURN u"
        # Register graph cognitive/session relationship types to avoid Neo4j schema warnings
        init_rel_query = """
        MERGE (u:User {id: '_internal_init'})
        MERGE (c:Concept {id: '_internal_init'})
        MERGE (s:LessonSession {session_key: '_internal_init'})
        MERGE (u)-[r1:HAS_LEARNED]->(c)
        MERGE (u)-[r2:HAS_MISCONCEPTION]->(c)
        MERGE (u)-[r3:ACTIVE_SESSION]->(s)
        MERGE (s)-[r4:PAUSED_AT]->(c)
        DELETE r1, r2, r3, r4, u, c, s
        """
        with self.driver.session() as session:
            session.run(query, user_id=user_id)
            session.run(init_rel_query)

    def save_table_of_contents(self, file_name: str, toc_tree: Dict[str, Any]):
        """Persist a document table of contents in Neo4j (with durable local disk snapshot)."""
        self._tocs_store()[file_name] = dict(toc_tree or {})
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (d:Document {source: $file_name})
        SET d.toc_json = $toc_json,
            d.updated_at = timestamp()
        """
        with self.driver.session() as session:
            session.run(query, file_name=file_name, toc_json=json.dumps(toc_tree, ensure_ascii=False))

    def get_table_of_contents(self, file_name: str) -> Dict[str, Any]:
        """Load a persisted document table of contents from Neo4j or offline store."""
        if not self._is_available():
            return dict(self._tocs_store().get(file_name) or {})
        query = """
        MATCH (d:Document {source: $file_name})
        RETURN d.toc_json AS toc_json
        """
        with self.driver.session() as session:
            record = session.run(query, file_name=file_name).single()
            if not record or not record.get("toc_json"):
                return dict(self._tocs_store().get(file_name) or {})
            try:
                return json.loads(record["toc_json"])
            except json.JSONDecodeError:
                return {}

    def delete_table_of_contents(self, file_name: str):
        """Delete persisted TOC metadata for one document."""
        self._tocs_store().pop(file_name, None)
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MATCH (d:Document {source: $file_name})
        DETACH DELETE d
        """
        with self.driver.session() as session:
            session.run(query, file_name=file_name)

    def save_knowledge_graph(self, nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]], file_name: str, chapter_name: str, section_title: str,
                            main_entities: List[str]):
        """Save Graph nodes (canonical English id + Vietnamese display_label) and pedagogical edges."""
        allowed_relations = {
            "PREREQUISITE_OF", "RELATES_TO", "PART_OF", "DESCRIBES", "VERSUS",
            "EXEMPLIFIES", "APPLIED_IN"
        }

        locator = f"{file_name}::{chapter_name}::{section_title}"
        concepts_store = self._concepts_store()
        edges_store = self._edges_store()

        prepared_nodes: List[Dict[str, Any]] = []
        for node in nodes:
            canonical_name = str(node.get("canonical_name") or node.get("name_en") or node.get("name") or "").strip()
            node_name = str(node.get("name") or canonical_name).strip()
            node_type = str(node.get("type", "concept")).strip()
            node_desc = str(node.get("description", "")).strip()

            if not canonical_name:
                continue

            raw_aliases = node.get("aliases", [])
            if isinstance(raw_aliases, list):
                aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
            elif raw_aliases:
                aliases = [str(raw_aliases).strip()]
            else:
                aliases = []

            if node_name and node_name != canonical_name and node_name not in aliases:
                aliases.append(node_name)

            raw_vn = str(node.get("display_label") or node.get("name_vn") or "").strip()
            if raw_vn and raw_vn.lower() != canonical_name.lower() and raw_vn not in aliases:
                aliases.append(raw_vn)

            clean_aliases = [a for a in dict.fromkeys(aliases) if a.lower() != canonical_name.lower()]
            display_label = self._pick_display_label(canonical_name, raw_vn, clean_aliases)

            existing_mem = concepts_store.get(canonical_name, {})
            merged_aliases = [
                a for a in dict.fromkeys([*existing_mem.get("aliases", []), *clean_aliases])
                if a.lower() != canonical_name.lower()
            ]
            locs = list(existing_mem.get("source_locators", []))
            if locator not in locs:
                locs.append(locator)
            final_label = (
                display_label
                if display_label != canonical_name
                else self._pick_display_label(canonical_name, existing_mem.get("display_label", ""), merged_aliases)
            )
            concepts_store[canonical_name] = {
                "id": canonical_name,
                "canonical_name": canonical_name,
                "display_label": final_label,
                "aliases": merged_aliases,
                "type": node_type or existing_mem.get("type", "concept"),
                "description": node_desc or existing_mem.get("description", ""),
                "is_main": bool(existing_mem.get("is_main", False) or (canonical_name in (main_entities or []))),
                "source_locators": locs,
            }
            prepared_nodes.append({
                "id": canonical_name,
                "canonical_name": canonical_name,
                "display_label": final_label,
                "aliases": clean_aliases,
                "type": node_type,
                "description": node_desc,
            })

        for main_ent in main_entities or []:
            cid = str(main_ent or "").strip()
            if not cid:
                continue
            entry = concepts_store.setdefault(cid, {
                "id": cid,
                "canonical_name": cid,
                "display_label": cid,
                "aliases": [],
                "type": "concept",
                "description": "",
                "is_main": True,
                "source_locators": [],
            })
            entry["is_main"] = True
            if locator not in entry.setdefault("source_locators", []):
                entry["source_locators"].append(locator)

        prepared_edges: List[Dict[str, str]] = []
        for e in edges or []:
            source = str(e.get("source", "")).strip()
            target = str(e.get("target", "")).strip()
            raw_rel = str(e.get("relation", "RELATES_TO")).strip().upper().replace(" ", "_")
            if not source or not target:
                continue
            rel = raw_rel if raw_rel in allowed_relations else "RELATES_TO"
            prepared_edges.append({"source": source, "target": target, "relation": rel})
            for ep in (source, target):
                ep_entry = concepts_store.setdefault(ep, {
                    "id": ep,
                    "canonical_name": ep,
                    "display_label": ep,
                    "aliases": [],
                    "type": "concept",
                    "description": "",
                    "is_main": False,
                    "source_locators": [],
                })
                if locator not in ep_entry.setdefault("source_locators", []):
                    ep_entry["source_locators"].append(locator)
            if not any(
                ed.get("source") == source and ed.get("target") == target and ed.get("relation") == rel
                for ed in edges_store
            ):
                edges_store.append({"source": source, "target": target, "relation": rel, "locator": locator})

        self._save_local_snapshot()
        if not self._is_available():
            return

        with self.driver.session() as session:
            for item in prepared_nodes:
                session.run("""
                MERGE (n:Concept {id: $id})
                SET n.type = $type
                SET n.description = $desc
                SET n.canonical_name = $canonical_name
                SET n.display_label = CASE WHEN $display_label <> $canonical_name THEN $display_label ELSE coalesce(n.display_label, $display_label) END
                SET n.aliases = [a IN coalesce(n.aliases, []) WHERE NOT a IN $aliases] + $aliases
                SET n.source_locators = CASE WHEN $loc IN coalesce(n.source_locators, []) THEN n.source_locators ELSE coalesce(n.source_locators, []) + $loc END
                """, id=item["id"], type=item["type"], desc=item["description"], canonical_name=item["canonical_name"], display_label=item["display_label"], aliases=item["aliases"], loc=locator)

            for main_ent in main_entities or []:
                if not main_ent:
                    continue
                session.run("""
                MERGE (c:Concept {id: $id})
                SET c.is_main = true
                SET c.source_locators = CASE WHEN $loc IN coalesce(c.source_locators, []) THEN c.source_locators ELSE coalesce(c.source_locators, []) + $loc END
                """, id=main_ent.strip(), loc=locator)

            for e in prepared_edges:
                cypher_query = f"""
                MERGE (c1:Concept {{id: $source}})
                SET c1.source_locators = CASE WHEN $loc IN coalesce(c1.source_locators, []) THEN c1.source_locators ELSE coalesce(c1.source_locators, []) + $loc END

                MERGE (c2:Concept {{id: $target}})
                SET c2.source_locators = CASE WHEN $loc IN coalesce(c2.source_locators, []) THEN c2.source_locators ELSE coalesce(c2.source_locators, []) + $loc END

                WITH c1, c2
                MERGE (c1)-[rel:{e['relation']}]->(c2)
                RETURN rel
                """
                session.run(cypher_query, source=e["source"], target=e["target"], loc=locator)

    def mark_concept_as_learned(self, concept_id: str, user_id: str = "guest_01"):
        clean_id = str(concept_id or "").strip()
        if not clean_id:
            return
        self._misconceptions_store().pop((user_id, clean_id), None)
        self._misconception_evidence_store().pop((user_id, clean_id), None)
        self._learned_store().setdefault(user_id, set()).add(clean_id)
        fsrs_store = self._fsrs_store()
        if (user_id, clean_id) not in fsrs_store:
            fsrs_store[(user_id, clean_id)] = create_initial_fsrs_card(rating=3)
        fsrs_json = json.dumps(fsrs_store[(user_id, clean_id)], ensure_ascii=False)
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        MERGE (c:Concept {id: $concept_id})
        WITH u, c
        OPTIONAL MATCH (u)-[m:HAS_MISCONCEPTION]->(c)
        DELETE m
        MERGE (u)-[r:HAS_LEARNED]->(c)
        SET r.timestamp = timestamp(),
            r.fsrs_json = coalesce(r.fsrs_json, $fsrs_json)
        """
        try:
            with self.driver.session() as session:
                session.run(query, user_id=user_id, concept_id=clean_id, fsrs_json=fsrs_json)
        except Exception as e:
            print(f"[Neo4j] [!] mark_concept_as_learned Error: {e}")

    def mark_concept_misconception(
        self,
        concept_id: str,
        detail: str,
        user_id: str = "guest_01",
        *,
        evidence_quote: str = "",
        source: str = "chat",
    ) -> None:
        """Persist a detected learner misconception edge with optional verbatim evidence and lapse FSRS."""
        if not concept_id or not str(concept_id).strip():
            return
        clean_id = str(concept_id).strip()
        clean_quote = str(evidence_quote or "").strip()
        clean_source = str(source or "chat").strip() or "chat"
        self._misconceptions_store()[(user_id, clean_id)] = detail
        self._misconception_evidence_store()[(user_id, clean_id)] = {
            "evidence_quote": clean_quote,
            "source": clean_source,
        }
        fsrs_store = self._fsrs_store()
        fsrs_store[(user_id, clean_id)] = schedule_fsrs_review(fsrs_store.get((user_id, clean_id)), rating=1)
        fsrs_json = json.dumps(fsrs_store[(user_id, clean_id)], ensure_ascii=False)
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        MERGE (c:Concept {id: $concept_id})
        MERGE (u)-[m:HAS_MISCONCEPTION]->(c)
        SET m.detail = $detail,
            m.evidence_quote = $evidence_quote,
            m.source = $source,
            m.fsrs_json = $fsrs_json,
            m.timestamp = timestamp()
        """
        try:
            with self.driver.session() as session:
                session.run(
                    query,
                    user_id=user_id,
                    concept_id=clean_id,
                    detail=detail,
                    evidence_quote=clean_quote,
                    source=clean_source,
                    fsrs_json=fsrs_json,
                )
        except Exception as e:
            print(f"[Neo4j] [!] mark_concept_misconception Error: {e}")

    def list_users(self) -> List[Dict[str, Any]]:
        """Return all registered learner profiles with AI cognitive style & FSRS due badge counts."""
        self._ensure_default_user()
        if self._is_available():
            try:
                with self.driver.session() as session:
                    recs = session.run(
                        "MATCH (u:User) WHERE u.id <> '_internal_init' "
                        "RETURN u.id AS id, coalesce(u.display_name, u.id) AS display_name, "
                        "coalesce(u.goal, '') AS goal, u.created_at AS created_at, "
                        "coalesce(u.preferred_language, 'vi') AS preferred_language, "
                        "u.cognitive_profile_json AS prof"
                    )
                    for r in recs:
                        uid = str(r["id"] or "").strip()
                        if uid and uid not in self._users_store():
                            self._users_store()[uid] = {
                                "id": uid,
                                "display_name": str(r["display_name"] or uid),
                                "goal": str(r["goal"] or ""),
                                "preferred_language": normalize_lang(r.get("preferred_language") or "vi"),
                                "created_at": r["created_at"] or int(time.time() * 1000),
                            }
                        if uid and r.get("prof") and uid not in self._profiles_store():
                            try:
                                parsed_p = json.loads(str(r["prof"]))
                                if isinstance(parsed_p, dict):
                                    self._profiles_store()[uid] = parsed_p
                            except Exception:
                                pass
            except Exception as exc:
                print(f"[Neo4j] [!] list_users Error: {exc}")

        out: List[Dict[str, Any]] = []
        users_map = self._users_store()
        ordered_ids = ["guest_01"] + sorted(k for k in users_map.keys() if k != "guest_01")
        for uid in ordered_ids:
            if uid not in users_map:
                continue
            u = users_map[uid]
            due_count = len(self.get_due_fsrs_cards(uid, limit=200))
            out.append({
                "user_id": uid,
                "display_name": str(u.get("display_name") or uid),
                "goal": str(u.get("goal") or ""),
                "preferred_language": normalize_lang(u.get("preferred_language") or "vi"),
                "created_at": u.get("created_at"),
                "cognitive_profile": self.get_learner_profile(uid),
                "due_count": due_count,
                "learned_count": len(self._learned_store().get(uid, set())),
            })
        return out

    def get_user_language(self, user_id: str = "guest_01") -> str:
        """Return preferred UI/tutor language ('vi' | 'en') for one learner profile."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        self._ensure_default_user()
        rec = self._users_store().get(clean_uid)
        if isinstance(rec, dict) and rec.get("preferred_language"):
            return normalize_lang(rec.get("preferred_language"))
        if self._is_available():
            try:
                with self.driver.session() as session:
                    row = session.run(
                        "MATCH (u:User {id: $user_id}) RETURN coalesce(u.preferred_language, 'vi') AS lang",
                        user_id=clean_uid,
                    ).single()
                    if row and row.get("lang"):
                        lang = normalize_lang(row.get("lang"))
                        if isinstance(rec, dict):
                            rec["preferred_language"] = lang
                        return lang
            except Exception:
                pass
        return "vi"

    def set_user_language(self, user_id: str, language: str) -> Dict[str, Any]:
        """Update preferred language ('vi' | 'en') on an existing or default learner profile."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = normalize_lang(language)
        self._ensure_default_user()
        existing = self._users_store().get(clean_uid, {})
        name = str(existing.get("display_name") or ("Học viên mặc định" if clean_uid == "guest_01" else clean_uid)).strip()
        goal = str(existing.get("goal") or "").strip()
        return self.upsert_user(clean_uid, name, goal, preferred_language=lang)

    def upsert_user(
        self,
        user_id: str,
        display_name: str,
        goal: str = "",
        preferred_language: str = "",
    ) -> Dict[str, Any]:
        """Create or update a learner profile with durable local + Neo4j persistence."""
        clean_uid = str(user_id or "").strip()
        clean_name = str(display_name or clean_uid).strip()
        clean_goal = str(goal or "").strip()
        if not clean_uid or not clean_name:
            raise ValueError("User ID and display name are required.")

        self._ensure_default_user()
        existing = self._users_store().get(clean_uid, {})
        resolved_lang = normalize_lang(preferred_language or existing.get("preferred_language") or "vi")
        record = {
            "id": clean_uid,
            "display_name": clean_name,
            "goal": clean_goal,
            "preferred_language": resolved_lang,
            "created_at": existing.get("created_at") or int(time.time() * 1000),
        }
        self._users_store()[clean_uid] = record
        self._save_local_snapshot()

        if self._is_available():
            try:
                with self.driver.session() as session:
                    session.run(
                        """
                        MERGE (u:User {id: $user_id})
                        SET u.display_name = $display_name,
                            u.goal = $goal,
                            u.preferred_language = $preferred_language,
                            u.created_at = coalesce(u.created_at, $created_at)
                        """,
                        user_id=clean_uid,
                        display_name=clean_name,
                        goal=clean_goal,
                        preferred_language=resolved_lang,
                        created_at=record["created_at"],
                    )
            except Exception as exc:
                print(f"[Neo4j] [!] upsert_user Error: {exc}")

        return {
            "user_id": clean_uid,
            "display_name": clean_name,
            "goal": clean_goal,
            "preferred_language": resolved_lang,
            "created_at": record["created_at"],
            "cognitive_profile": self.get_learner_profile(clean_uid),
            "due_count": len(self.get_due_fsrs_cards(clean_uid, limit=200)),
            "learned_count": len(self._learned_store().get(clean_uid, set())),
        }

    def delete_user(self, user_id: str) -> bool:
        """Delete a non-default learner profile and all its isolated graph progress/chat/FSRS state."""
        clean_uid = str(user_id or "").strip()
        if not clean_uid:
            raise ValueError("User ID is required.")
        self._ensure_default_user()
        if clean_uid == "guest_01":
            raise ValueError("Hồ sơ mặc định không thể xóa; hãy dùng 'Đặt lại tiến độ'.")
        if len(self._users_store()) <= 1:
            raise ValueError("Không thể xóa hồ sơ cuối cùng.")
        if clean_uid not in self._users_store():
            return False

        self.reset_user_data(clean_uid)
        self._users_store().pop(clean_uid, None)
        self._save_local_snapshot()
        if self._is_available():
            try:
                with self.driver.session() as session:
                    session.run("MATCH (u:User {id: $user_id}) DETACH DELETE u", user_id=clean_uid)
            except Exception as exc:
                print(f"[Neo4j] [!] delete_user Error: {exc}")
        return True

    def record_fsrs_review(
        self,
        user_id: str,
        concept_id: str,
        rating: int,
        now_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Schedule FSRS review for one concept and apply 0.35x implicit boost to learned 1-hop prerequisites."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        clean_cid = str(concept_id or "").strip()
        if not clean_cid:
            raise ValueError("Concept ID is required.")
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        r_val = max(1, min(4, int(rating)))

        fsrs_store = self._fsrs_store()
        prev_card = fsrs_store.get((clean_uid, clean_cid))
        new_card = schedule_fsrs_review(prev_card, r_val, now_ms=ts)
        fsrs_store[(clean_uid, clean_cid)] = new_card

        if r_val >= 2:
            self._learned_store().setdefault(clean_uid, set()).add(clean_cid)
        if r_val >= 3:
            self._misconceptions_store().pop((clean_uid, clean_cid), None)
            self._misconception_evidence_store().pop((clean_uid, clean_cid), None)

        fsrs_json = json.dumps(new_card, ensure_ascii=False)
        boosted_prerequisites: List[str] = []

        if self._is_available():
            try:
                with self.driver.session() as session:
                    if r_val >= 2:
                        session.run(
                            """
                            MERGE (u:User {id: $user_id})
                            MERGE (c:Concept {id: $cid})
                            MERGE (u)-[h:HAS_LEARNED]->(c)
                            SET h.fsrs_json = $fsrs_json,
                                h.timestamp = coalesce(h.timestamp, $ts)
                            """,
                            user_id=clean_uid,
                            cid=clean_cid,
                            fsrs_json=fsrs_json,
                            ts=ts,
                        )
                        if r_val >= 3:
                            session.run(
                                "MATCH (u:User {id: $user_id})-[m:HAS_MISCONCEPTION]->(c:Concept {id: $cid}) DELETE m",
                                user_id=clean_uid,
                                cid=clean_cid,
                            )
                    else:
                        session.run(
                            """
                            MATCH (u:User {id: $user_id}), (c:Concept {id: $cid})
                            OPTIONAL MATCH (u)-[h:HAS_LEARNED]->(c)
                            FOREACH (_ IN CASE WHEN h IS NOT NULL THEN [1] ELSE [] END | SET h.fsrs_json = $fsrs_json)
                            OPTIONAL MATCH (u)-[m:HAS_MISCONCEPTION]->(c)
                            FOREACH (_ IN CASE WHEN m IS NOT NULL THEN [1] ELSE [] END | SET m.fsrs_json = $fsrs_json)
                            """,
                            user_id=clean_uid,
                            cid=clean_cid,
                            fsrs_json=fsrs_json,
                        )
            except Exception as exc:
                print(f"[Neo4j] [!] record_fsrs_review DB update Error: {exc}")

        # 1-hop PREREQUISITE_OF implicit stability propagation (0.35x) on recall success
        delta_s = float(new_card.get("delta_stability", 0.0) or 0.0)
        if r_val >= 3 and delta_s > 0.0:
            learned_set = set(self._learned_store().get(clean_uid, set()))
            direct_prereqs: set[str] = {
                str(e.get("source") or "").strip()
                for e in self._edges_store()
                if e.get("relation") == "PREREQUISITE_OF" and str(e.get("target") or "").strip() == clean_cid
            }
            if self._is_available():
                try:
                    with self.driver.session() as session:
                        res = session.run(
                            """
                            MATCH (p:Concept)-[:PREREQUISITE_OF]->(c:Concept {id: $cid})
                            MATCH (u:User {id: $user_id})-[h:HAS_LEARNED]->(p)
                            WHERE NOT (u)-[:HAS_MISCONCEPTION]->(p)
                            RETURN p.id AS pid, h.fsrs_json AS p_fsrs
                            """,
                            user_id=clean_uid,
                            cid=clean_cid,
                        )
                        for rec in res:
                            pid = str(rec["pid"] or "").strip()
                            if pid:
                                direct_prereqs.add(pid)
                                learned_set.add(pid)
                                if rec.get("p_fsrs") and (clean_uid, pid) not in fsrs_store:
                                    try:
                                        fsrs_store[(clean_uid, pid)] = json.loads(str(rec["p_fsrs"]))
                                    except Exception:
                                        pass
                except Exception as exc:
                    print(f"[Neo4j] [!] record_fsrs_review prereq lookup Error: {exc}")

            for pid in sorted(direct_prereqs):
                if not pid or pid == clean_cid:
                    continue
                if pid not in learned_set or (clean_uid, pid) in self._misconceptions_store():
                    continue
                p_card = fsrs_store.get((clean_uid, pid)) or create_initial_fsrs_card(rating=3, now_ms=ts - DAY_MS)
                boosted = apply_implicit_prerequisite_credit(p_card, delta_s, credit_factor=0.35, now_ms=ts)
                fsrs_store[(clean_uid, pid)] = boosted
                boosted_prerequisites.append(pid)
                if self._is_available():
                    try:
                        with self.driver.session() as session:
                            session.run(
                                "MATCH (u:User {id: $user_id})-[h:HAS_LEARNED]->(p:Concept {id: $pid}) "
                                "SET h.fsrs_json = $fsrs_json",
                                user_id=clean_uid,
                                pid=pid,
                                fsrs_json=json.dumps(boosted, ensure_ascii=False),
                            )
                    except Exception:
                        pass

        self._save_local_snapshot()
        r_pct = int(round(compute_retrievability(new_card["stability"], new_card["last_review_ms"], now_ms=ts) * 100))
        return {
            "concept_id": clean_cid,
            "card": new_card,
            "retrievability": r_pct,
            "interval_previews": preview_rating_intervals(new_card, now_ms=ts),
            "boosted_prerequisites": boosted_prerequisites,
        }

    def get_due_fsrs_cards(
        self,
        user_id: str = "guest_01",
        file_name: str = "",
        limit: int = 30,
        now_ms: Optional[int] = None,
        allowed_files: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Return FSRS flashcards due for review (misconceptions first, then lowest retrievability)."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        clean_file = str(file_name or "").strip()
        if allowed_files is not None:
            allowed_list = [str(f).strip() for f in allowed_files if str(f).strip()]
            if not allowed_list:
                return []
            file_prefixes = [f"{f}::" for f in allowed_list]
        elif clean_file:
            file_prefixes = [f"{clean_file}::"]
        else:
            file_prefixes = []
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        safe_limit = max(1, min(int(limit or 30), 200))

        concepts_map = dict(self._concepts_store())
        learned_set = set(self._learned_store().get(clean_uid, set()))
        fsrs_store = self._fsrs_store()
        misc_map = {
            cid: detail
            for (uid, cid), detail in self._misconceptions_store().items()
            if uid == clean_uid
        }

        if self._is_available():
            try:
                with self.driver.session() as session:
                    recs = session.run(
                        """
                        MATCH (u:User {id: $user_id})
                        OPTIONAL MATCH (u)-[h:HAS_LEARNED]->(c1:Concept)
                        WITH u, collect({c: c1, fsrs: h.fsrs_json}) AS learned_rows
                        OPTIONAL MATCH (u)-[m:HAS_MISCONCEPTION]->(c2:Concept)
                        RETURN learned_rows, collect({c: c2, detail: coalesce(m.detail,''), fsrs: m.fsrs_json}) AS misc_rows
                        """,
                        user_id=clean_uid,
                    ).single()
                    if recs:
                        for row in recs.get("learned_rows") or []:
                            c = row.get("c")
                            if not c:
                                continue
                            cid = str(c.get("id") or "")
                            if cid:
                                learned_set.add(cid)
                                if row.get("fsrs") and (clean_uid, cid) not in fsrs_store:
                                    try:
                                        fsrs_store[(clean_uid, cid)] = json.loads(str(row["fsrs"]))
                                    except Exception:
                                        pass
                                if cid not in concepts_map:
                                    concepts_map[cid] = dict(c)
                        for row in recs.get("misc_rows") or []:
                            c = row.get("c")
                            if not c:
                                continue
                            cid = str(c.get("id") or "")
                            if cid:
                                misc_map.setdefault(cid, str(row.get("detail") or ""))
                                if row.get("fsrs") and (clean_uid, cid) not in fsrs_store:
                                    try:
                                        fsrs_store[(clean_uid, cid)] = json.loads(str(row["fsrs"]))
                                    except Exception:
                                        pass
                                if cid not in concepts_map:
                                    concepts_map[cid] = dict(c)
            except Exception as exc:
                print(f"[Neo4j] [!] get_due_fsrs_cards Error: {exc}")

        candidate_ids = set(learned_set) | set(misc_map.keys()) | {
            cid for (uid, cid) in fsrs_store.keys() if uid == clean_uid
        }
        edges = self._edges_store()

        due_rows: List[Tuple[Tuple[int, float, int], Dict[str, Any]]] = []
        for cid in candidate_ids:
            c_meta = concepts_map.get(cid, {})
            locs = [str(l) for l in (c_meta.get("source_locators") or [])]
            if file_prefixes:
                if allowed_files is not None:
                    if not locs or not any(l.startswith(p) for l in locs for p in file_prefixes):
                        continue
                elif locs and not any(l.startswith(p) for l in locs for p in file_prefixes):
                    continue

            has_misc = cid in misc_map
            card = fsrs_store.get((clean_uid, cid))
            if card is None:
                # Baseline review card ready for first scheduled check
                card = create_initial_fsrs_card(rating=1 if has_misc else 3, now_ms=ts - (0 if has_misc else 3 * DAY_MS))
                if not has_misc:
                    card["next_review_ms"] = ts

            r_float = compute_retrievability(
                float(card.get("stability", 3.173) or 3.173),
                int(card.get("last_review_ms", ts) or ts),
                now_ms=ts,
            )
            next_ms = int(card.get("next_review_ms", ts) or ts)
            is_due = has_misc or (next_ms <= ts) or (r_float < 0.90)
            if not is_due:
                continue

            canon = str(c_meta.get("canonical_name") or cid)
            aliases = list(c_meta.get("aliases") or [])
            d_label = self._pick_display_label(canon, str(c_meta.get("display_label") or ""), aliases)
            first_loc = next(
                (l for l in locs if (not file_prefixes or any(l.startswith(p) for p in file_prefixes))),
                locs[0] if locs else "",
            )
            loc_parts = first_loc.split("::") if first_loc else []
            src_file = loc_parts[0] if len(loc_parts) >= 1 else ""
            sec_name = loc_parts[2] if len(loc_parts) >= 3 else (loc_parts[1] if len(loc_parts) == 2 else "")

            prereqs = sorted({
                self._pick_display_label(
                    str(e.get("source") or ""),
                    str((concepts_map.get(str(e.get("source") or ""), {})).get("display_label") or ""),
                    list((concepts_map.get(str(e.get("source") or ""), {})).get("aliases") or []),
                )
                for e in edges
                if e.get("relation") == "PREREQUISITE_OF" and str(e.get("target") or "").strip() == cid
            })

            due_rows.append((
                (0 if has_misc else 1, r_float, next_ms),
                {
                    "concept_id": cid,
                    "label": d_label,
                    "display_label": d_label,
                    "canonical_name": canon,
                    "description": str(c_meta.get("description") or ""),
                    "source_file": src_file,
                    "source_label": self.format_source_label(src_file) if src_file else "",
                    "section": sec_name,
                    "retrievability": int(round(r_float * 100)),
                    "stability": float(card.get("stability", 3.173) or 3.173),
                    "difficulty": float(card.get("difficulty", 5.0) or 5.0),
                    "reps": int(card.get("reps", 1) or 1),
                    "lapses": int(card.get("lapses", 0) or 0),
                    "next_review_ms": next_ms,
                    "has_misconception": has_misc,
                    "misconception_detail": misc_map.get(cid, ""),
                    "prerequisites": prereqs[:5],
                    "interval_previews": preview_rating_intervals(card, now_ms=ts),
                },
            ))

        due_rows.sort(key=lambda item: item[0])
        return [row[1] for row in due_rows[:safe_limit]]

    def get_user_learned_concepts(self, user_id: str = "guest_01") -> List[str]:
        """Return sorted learned concept IDs from local snapshot and live Neo4j ``HAS_LEARNED`` edges."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        learned = set(self._learned_store().get(clean_uid, set()))
        if self._is_available():
            try:
                with self.driver.session() as session:
                    rec = session.run(
                        "MATCH (u:User {id: $user_id})-[:HAS_LEARNED]->(c:Concept) "
                        "RETURN collect(DISTINCT c.id) AS ids",
                        user_id=clean_uid,
                    ).single()
                    if rec:
                        for raw_id in (rec.get("ids") or []):
                            cid = str(raw_id or "").strip()
                            if cid:
                                learned.add(cid)
            except Exception as exc:
                print(f"[Neo4j] [!] get_user_learned_concepts Error: {exc}")
        return sorted(learned)

    def get_concept_readiness(
        self,
        user_id: str,
        concept_ids: List[str],
        now_ms: Optional[int] = None,
        language: str = "vi",
    ) -> List[Dict[str, Any]]:
        """Return SemanticDAG + FSRS readiness status for each concept ID in both local and Neo4j modes."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        lang = normalize_lang(language)
        ordered_ids = list(
            dict.fromkeys(str(cid or "").strip() for cid in (concept_ids or []) if str(cid or "").strip())
        )
        if not ordered_ids:
            return []

        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        concepts_store = self._concepts_store()
        learned_set = set(self._learned_store().get(clean_uid, set()))
        fsrs_store = self._fsrs_store()
        misc_map: Dict[str, str] = {
            cid: detail
            for (uid, cid), detail in self._misconceptions_store().items()
            if uid == clean_uid
        }
        remote_meta: Dict[str, Dict[str, Any]] = {}
        remote_fsrs: Dict[str, Dict[str, Any]] = {}

        if self._is_available():
            try:
                with self.driver.session() as session:
                    rows = session.run(
                        """
                        UNWIND $concept_ids AS cid
                        OPTIONAL MATCH (c:Concept {id: cid})
                        OPTIONAL MATCH (u:User {id: $user_id})-[h:HAS_LEARNED]->(c)
                        OPTIONAL MATCH (u)-[m:HAS_MISCONCEPTION]->(c)
                        RETURN cid AS concept_id,
                               coalesce(c.canonical_name, cid) AS canonical_name,
                               coalesce(c.display_label, '') AS display_label,
                               coalesce(c.aliases, []) AS aliases,
                               h IS NOT NULL AS is_learned,
                               h.fsrs_json AS h_fsrs,
                               m IS NOT NULL AS has_misc,
                               coalesce(m.detail, '') AS misc_detail,
                               m.fsrs_json AS m_fsrs
                        """,
                        user_id=clean_uid,
                        concept_ids=ordered_ids,
                    )
                    for row in rows:
                        cid = str(row.get("concept_id") or "").strip()
                        if not cid:
                            continue
                        remote_meta[cid] = {
                            "canonical_name": str(row.get("canonical_name") or cid),
                            "display_label": str(row.get("display_label") or ""),
                            "aliases": list(row.get("aliases") or []),
                        }
                        if row.get("is_learned"):
                            learned_set.add(cid)
                        if row.get("has_misc"):
                            misc_map.setdefault(cid, str(row.get("misc_detail") or ""))
                        raw_fsrs = row.get("m_fsrs") or row.get("h_fsrs")
                        if raw_fsrs and (clean_uid, cid) not in fsrs_store:
                            try:
                                parsed_card = json.loads(str(raw_fsrs))
                                if isinstance(parsed_card, dict):
                                    remote_fsrs[cid] = parsed_card
                            except Exception:
                                pass
            except Exception as exc:
                print(f"[Neo4j] [!] get_concept_readiness Error: {exc}")

        results: List[Dict[str, Any]] = []
        for cid in ordered_ids:
            local_meta = concepts_store.get(cid) if isinstance(concepts_store.get(cid), dict) else {}
            r_meta = remote_meta.get(cid, {})
            canon = str(local_meta.get("canonical_name") or r_meta.get("canonical_name") or cid)
            explicit_lbl = str(local_meta.get("display_label") or r_meta.get("display_label") or "")
            aliases = list(dict.fromkeys([*(local_meta.get("aliases") or []), *(r_meta.get("aliases") or [])]))
            if lang == "en":
                label = canon if canon else self._pick_display_label(canon, explicit_lbl, aliases)
            else:
                label = self._pick_display_label(canon, explicit_lbl, aliases)

            has_misc = cid in misc_map
            misc_detail = str(misc_map.get(cid) or "")
            card = fsrs_store.get((clean_uid, cid)) or remote_fsrs.get(cid)
            is_learned = cid in learned_set

            if has_misc:
                status = "has_misconception"
            elif card is not None:
                next_ms = int(card.get("next_review_ms", ts) or ts)
                r_float = compute_retrievability(
                    float(card.get("stability", 3.173) or 3.173),
                    int(card.get("last_review_ms", ts) or ts),
                    now_ms=ts,
                )
                if next_ms <= ts or r_float < 0.90:
                    status = "due"
                else:
                    status = "learned"
            elif is_learned:
                status = "learned"
            else:
                status = "unlearned"

            results.append(
                {
                    "concept_id": cid,
                    "label": label,
                    "canonical_name": canon,
                    "display_label": explicit_lbl,
                    "status": status,
                    "misconception_detail": misc_detail,
                }
            )
        return results

    def save_lesson_session(
        self,
        user_id: str,
        file_name: str,
        section_title: str,
        session_data: Dict[str, Any],
        paused_concept: str = "",
    ) -> None:
        """Persist a paused Socratic LessonSession node and PAUSED_AT pointer in Neo4j."""
        session_key = self._make_session_key(user_id, file_name, section_title)
        target_concept = str(paused_concept or session_data.get("paused_concept", "")).strip()
        norm_depth = "express" if str(session_data.get("depth_mode") or "").strip().lower() == "express" else "deep"
        stored = {
            **session_data,
            "session_key": session_key,
            "user_id": user_id,
            "file": file_name,
            "section": section_title,
            "depth_mode": norm_depth,
            "paused_concept": target_concept,
        }
        self._sessions_store()[session_key] = dict(stored)
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        MERGE (s:LessonSession {session_key: $session_key})
        MERGE (u)-[:ACTIVE_SESSION]->(s)
        SET s.session_id = $session_id,
            s.file = $file,
            s.section = $section,
            s.status = $status,
            s.depth_mode = $depth_mode,
            s.current_step_idx = $current_step_idx,
            s.total_steps = $total_steps,
            s.paused_agent = $paused_agent,
            s.next_agent = $next_agent,
            s.paused_concept = $paused_concept,
            s.pending_question = $pending_question,
            s.target_figure_id = $target_figure_id,
            s.target_hotspot_label = $target_hotspot_label,
            s.target_box_json = $target_box_json,
            s.board_state_json = $board_state_json,
            s.pending_blank_json = $pending_blank_json,
            s.call_stack_json = $call_stack_json,
            s.active_frame_json = $active_frame_json,
            s.blackboard_json = $blackboard_json,
            s.step_data_json = $step_data_json,
            s.updated_at = timestamp()
        WITH s
        OPTIONAL MATCH (s)-[old_p:PAUSED_AT]->(:Concept)
        DELETE old_p
        """
        link_query = """
        MATCH (s:LessonSession {session_key: $session_key})
        MERGE (c:Concept {id: $paused_concept})
        MERGE (s)-[:PAUSED_AT]->(c)
        """
        try:
            with self.driver.session() as session:
                session.run(
                    query,
                    user_id=user_id,
                    session_key=session_key,
                    session_id=str(stored.get("session_id", "")),
                    file=file_name,
                    section=section_title,
                    status=str(stored.get("status", "WAITING_SOCRATIC")),
                    depth_mode=norm_depth,
                    current_step_idx=int(stored.get("current_step_idx", 1)),
                    total_steps=int(stored.get("total_steps", 1)),
                    paused_agent=str(stored.get("paused_agent", "")),
                    next_agent=str(stored.get("next_agent", "")),
                    paused_concept=target_concept,
                    pending_question=str(stored.get("pending_question", "")),
                    target_figure_id=str(stored.get("target_figure_id", "")),
                    target_hotspot_label=str(stored.get("target_hotspot_label", "")),
                    target_box_json=json.dumps(stored.get("target_box")) if stored.get("target_box") else "",
                    board_state_json=json.dumps(stored.get("board_state"), ensure_ascii=False) if stored.get("board_state") else "",
                    pending_blank_json=json.dumps(stored.get("pending_blank"), ensure_ascii=False) if stored.get("pending_blank") else "",
                    call_stack_json=json.dumps(stored.get("call_stack"), ensure_ascii=False) if stored.get("call_stack") else "",
                    active_frame_json=json.dumps(stored.get("active_frame"), ensure_ascii=False) if stored.get("active_frame") else "",
                    blackboard_json=str(stored.get("blackboard_json", "{}")),
                    step_data_json=str(stored.get("step_data_json", "{}")),
                )
                if target_concept:
                    session.run(link_query, session_key=session_key, paused_concept=target_concept)
        except Exception as e:
            print(f"[Neo4j] [!] save_lesson_session Error: {e}")

    def get_lesson_session(self, user_id: str, file_name: str, section_title: str) -> Optional[Dict[str, Any]]:
        """Retrieve an active LessonSession checkpoint from Neo4j or offline store."""
        session_key = self._make_session_key(user_id, file_name, section_title)
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:ACTIVE_SESSION]->(s:LessonSession {session_key: $session_key})
            RETURN properties(s) AS props
            """
            try:
                with self.driver.session() as session:
                    record = session.run(query, user_id=user_id, session_key=session_key).single()
                    if record and record.get("props"):
                        return dict(record["props"])
            except Exception as e:
                print(f"[Neo4j] [!] get_lesson_session Error: {e}")

        cached = self._sessions_store().get(session_key)
        return dict(cached) if cached is not None else None

    def list_lesson_sessions(self, user_id: str, file_name: str = "") -> List[Dict[str, Any]]:
        """List all active/parked LessonSession checkpoints for a user (optionally scoped to one document)."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        clean_file = str(file_name or "").strip()
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:ACTIVE_SESSION]->(s:LessonSession)
            WHERE ($file_name = '' OR coalesce(s.file, '') = $file_name)
            RETURN properties(s) AS props
            ORDER BY coalesce(s.updated_at, 0) DESC
            """
            try:
                with self.driver.session() as session:
                    res = session.run(query, user_id=clean_uid, file_name=clean_file)
                    return [dict(r["props"]) for r in res if r.get("props")]
            except Exception as e:
                print(f"[Neo4j] [!] list_lesson_sessions Error: {e}")

        prefix = f"{clean_uid}::"
        matched: List[Dict[str, Any]] = []
        for k, v in self._sessions_store().items():
            if not str(k).startswith(prefix) or not isinstance(v, dict):
                continue
            if clean_file and str(v.get("file") or "") != clean_file:
                continue
            matched.append(dict(v))
        return matched

    def clear_lesson_session(self, user_id: str, file_name: str, section_title: str) -> None:
        """Delete an active LessonSession node once completed or reset."""
        session_key = self._make_session_key(user_id, file_name, section_title)
        self._sessions_store().pop(session_key, None)
        self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MATCH (u:User {id: $user_id})-[:ACTIVE_SESSION]->(s:LessonSession {session_key: $session_key})
        DETACH DELETE s
        """
        try:
            with self.driver.session() as session:
                session.run(query, user_id=user_id, session_key=session_key)
        except Exception as e:
            print(f"[Neo4j] [!] clear_lesson_session Error: {e}")

    def update_course_sessions_depth_mode(
        self,
        user_id: str,
        target_files: List[str],
        to_mode: str,
    ) -> List[str]:
        """Update depth_mode across all active/parked LessonSessions for a course without touching board/progress."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        normalized_mode = "express" if str(to_mode or "").strip().lower() == "express" else "deep"
        target_list = [str(f or "").strip() for f in (target_files or []) if str(f or "").strip()]
        target_set = set(target_list)
        if not target_set:
            return []

        migrated: List[str] = []
        seen_sections: set[str] = set()
        prefix = f"{clean_uid}::"

        with self._get_snapshot_lock():
            sessions = self._sessions_store()
            changed = False
            for key, sess in list(sessions.items()):
                if not isinstance(sess, dict):
                    continue
                if not (str(key).startswith(prefix) or str(sess.get("user_id") or "") == clean_uid):
                    continue
                if str(sess.get("file") or "").strip() not in target_set:
                    continue
                sess["depth_mode"] = normalized_mode
                raw_sd = sess.get("step_data_json")
                if isinstance(raw_sd, str) and raw_sd.strip():
                    try:
                        sd_obj = json.loads(raw_sd)
                        if isinstance(sd_obj, dict):
                            sd_obj["depth_mode"] = normalized_mode
                            sess["step_data_json"] = json.dumps(sd_obj, ensure_ascii=False)
                    except Exception:
                        pass
                raw_bb = sess.get("blackboard_json")
                if isinstance(raw_bb, str) and raw_bb.strip():
                    try:
                        bb_obj = json.loads(raw_bb)
                        if isinstance(bb_obj, dict):
                            arts = bb_obj.setdefault("artifacts", {})
                            if isinstance(arts, dict):
                                arts["depth_mode"] = normalized_mode
                            sess["blackboard_json"] = json.dumps(bb_obj, ensure_ascii=False)
                    except Exception:
                        pass
                sec = str(sess.get("section") or "").strip()
                if sec and sec not in seen_sections:
                    seen_sections.add(sec)
                    migrated.append(sec)
                changed = True
            if changed:
                self._save_local_snapshot()

        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:ACTIVE_SESSION]->(s:LessonSession)
            WHERE coalesce(s.file, '') IN $target_files
            SET s.depth_mode = $to_mode,
                s.updated_at = timestamp()
            RETURN s.session_key AS session_key,
                   s.section AS section,
                   s.step_data_json AS step_data_json,
                   s.blackboard_json AS blackboard_json
            """
            try:
                with self.driver.session() as session:
                    recs = list(
                        session.run(
                            query,
                            user_id=clean_uid,
                            target_files=sorted(target_set),
                            to_mode=normalized_mode,
                        )
                    )
                    for rec in recs:
                        sec = str(rec.get("section") or "").strip()
                        if sec and sec not in seen_sections:
                            seen_sections.add(sec)
                            migrated.append(sec)
                        skey = str(rec.get("session_key") or "").strip()
                        new_sd = None
                        new_bb = None
                        raw_sd = rec.get("step_data_json")
                        if isinstance(raw_sd, str) and raw_sd.strip():
                            try:
                                sd_obj = json.loads(raw_sd)
                                if isinstance(sd_obj, dict):
                                    sd_obj["depth_mode"] = normalized_mode
                                    new_sd = json.dumps(sd_obj, ensure_ascii=False)
                            except Exception:
                                pass
                        raw_bb = rec.get("blackboard_json")
                        if isinstance(raw_bb, str) and raw_bb.strip():
                            try:
                                bb_obj = json.loads(raw_bb)
                                if isinstance(bb_obj, dict):
                                    arts = bb_obj.setdefault("artifacts", {})
                                    if isinstance(arts, dict):
                                        arts["depth_mode"] = normalized_mode
                                    new_bb = json.dumps(bb_obj, ensure_ascii=False)
                            except Exception:
                                pass
                        if skey and (new_sd is not None or new_bb is not None):
                            session.run(
                                """
                                MATCH (s:LessonSession {session_key: $skey})
                                SET s.step_data_json = coalesce($new_sd, s.step_data_json),
                                    s.blackboard_json = coalesce($new_bb, s.blackboard_json)
                                """,
                                skey=skey,
                                new_sd=new_sd,
                                new_bb=new_bb,
                            )
            except Exception as e:
                print(f"[Neo4j] [!] update_course_sessions_depth_mode Error: {e}")

        return migrated

    def count_course_learning_artifacts(self, user_id: str, target_files: List[str]) -> Dict[str, int]:
        """Count existing mastery, FSRS cards, board sheets, chat turns, and handovers for lossless switch audits."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        target_list = [str(f or "").strip() for f in (target_files or []) if str(f or "").strip()]
        target_set = set(target_list)
        doc_prefixes = [f"{fn}::" for fn in target_list]

        concepts_map = dict(self._concepts_store())
        learned_set = set(self._learned_store().get(clean_uid, set()))
        fsrs_keys = {
            cid for (uid, cid) in self._fsrs_store().keys() if uid == clean_uid
        }

        if self._is_available():
            try:
                with self.driver.session() as session:
                    rec = session.run(
                        """
                        MATCH (u:User {id: $user_id})
                        OPTIONAL MATCH (u)-[:HAS_LEARNED]->(c1:Concept)
                        WITH u, collect({c: c1}) AS lrows
                        OPTIONAL MATCH (u)-[:HAS_MISCONCEPTION]->(c2:Concept)
                        RETURN lrows, collect({c: c2}) AS mrows
                        """,
                        user_id=clean_uid,
                    ).single()
                    if rec:
                        for row in (rec.get("lrows") or []):
                            c = row.get("c")
                            if not c:
                                continue
                            cid = str(c.get("id") or "").strip()
                            if cid:
                                learned_set.add(cid)
                                fsrs_keys.add(cid)
                                if cid not in concepts_map:
                                    concepts_map[cid] = dict(c)
                        for row in (rec.get("mrows") or []):
                            c = row.get("c")
                            if not c:
                                continue
                            cid = str(c.get("id") or "").strip()
                            if cid:
                                fsrs_keys.add(cid)
                                if cid not in concepts_map:
                                    concepts_map[cid] = dict(c)
            except Exception:
                pass

        def _concept_in_scope(cid: str) -> bool:
            if not doc_prefixes:
                return False
            c_meta = concepts_map.get(cid)
            if not isinstance(c_meta, dict):
                return False
            locs = [str(loc) for loc in (c_meta.get("source_locators") or [])]
            return any(loc.startswith(pref) for loc in locs for pref in doc_prefixes)

        scoped_learned = {cid for cid in learned_set if _concept_in_scope(cid)}
        mastery_count = len(scoped_learned)

        scoped_fsrs = {cid for cid in fsrs_keys if cid in scoped_learned or _concept_in_scope(cid)}
        fsrs_count = len(scoped_fsrs)

        # Count board sheets across active/parked sessions for target_files
        seen_sess_keys: set[str] = set()
        board_sheets_count = 0

        def _count_sheets_in_session(sess_dict: Dict[str, Any]) -> int:
            bs = sess_dict.get("board_state")
            if not isinstance(bs, dict) and isinstance(sess_dict.get("board_state_json"), str) and sess_dict["board_state_json"].strip():
                try:
                    parsed = json.loads(sess_dict["board_state_json"])
                    if isinstance(parsed, dict):
                        bs = parsed
                except Exception:
                    bs = None
            if not isinstance(bs, dict) and isinstance(sess_dict.get("blackboard_json"), str) and sess_dict["blackboard_json"].strip():
                try:
                    bb_parsed = json.loads(sess_dict["blackboard_json"])
                    if isinstance(bb_parsed, dict):
                        art_bs = (bb_parsed.get("artifacts") or {}).get("board_state")
                        if isinstance(art_bs, dict):
                            bs = art_bs
                except Exception:
                    bs = None
            if isinstance(bs, dict):
                sheets = bs.get("sheets")
                if isinstance(sheets, list):
                    return len(sheets)
                return 1
            return 0

        for fn in target_list:
            for sess in self.list_lesson_sessions(clean_uid, fn):
                if not isinstance(sess, dict):
                    continue
                skey = str(sess.get("session_key") or f"{clean_uid}::{fn}::{sess.get('section', '')}")
                if skey in seen_sess_keys:
                    continue
                seen_sess_keys.add(skey)
                board_sheets_count += _count_sheets_in_session(sess)

        # Count chat turns without 200-item cap
        chat_turns_count = 0
        if self._is_available() and target_set:
            try:
                with self.driver.session() as session:
                    rec = session.run(
                        """
                        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
                        WHERE coalesce(t.file, '') IN $target_files
                        RETURN count(t) AS cnt
                        """,
                        user_id=clean_uid,
                        target_files=sorted(target_set),
                    ).single()
                    if rec is not None and rec.get("cnt") is not None:
                        chat_turns_count = int(rec["cnt"])
            except Exception:
                chat_turns_count = 0
        else:
            with self._get_snapshot_lock():
                raw_turns = list(self._turns_store().get(clean_uid, []))
            chat_turns_count = sum(
                1 for t in raw_turns if isinstance(t, dict) and str(t.get("file") or "").strip() in target_set
            )

        handovers_count = 0
        for fn in target_list:
            try:
                handovers_count += len(self.list_section_handovers(clean_uid, fn))
            except Exception:
                pass

        return {
            "mastery_count": mastery_count,
            "fsrs_count": fsrs_count,
            "board_sheets_count": board_sheets_count,
            "chat_turns_count": chat_turns_count,
            "handovers_count": handovers_count,
        }

    def reset_user_data(self, user_id: str = "guest_01"):
        with self._get_snapshot_lock():
            for key in [k for k in self._sessions_store() if k.startswith(f"{user_id}::")]:
                self._sessions_store().pop(key, None)
            for key in [k for k in self._misconceptions_store() if k[0] == user_id]:
                self._misconceptions_store().pop(key, None)
            for key in [k for k in self._misconception_evidence_store() if k[0] == user_id]:
                self._misconception_evidence_store().pop(key, None)
            for key in [k for k in self._fsrs_store() if k[0] == user_id]:
                self._fsrs_store().pop(key, None)
            self._learned_store().pop(user_id, None)
            self._profiles_store().pop(user_id, None)
            for key in [k for k in self._handovers_store() if k.startswith(f"{user_id}::")]:
                self._handovers_store().pop(key, None)
            for key in [k for k in self._bridges_store() if k[0] == user_id]:
                self._bridges_store().pop(key, None)
            self._turns_store().pop(user_id, None)
            self._save_local_snapshot()
        if not self._is_available():
            return
        query_turns = "MATCH (u:User {id: $user_id})-[r:HAS_TURN]->(t:ChatTurn) DETACH DELETE t"
        query_learned = "MATCH (u:User {id: $user_id})-[r:HAS_LEARNED]->(c:Concept) DELETE r"
        query_misc = "MATCH (u:User {id: $user_id})-[m:HAS_MISCONCEPTION]->(c:Concept) DELETE m"
        query_sess = "MATCH (u:User {id: $user_id})-[:ACTIVE_SESSION]->(s:LessonSession) DETACH DELETE s"
        query_handover = "MATCH (u:User {id: $user_id})-[:HAS_HANDOVER]->(h:SectionHandover) DETACH DELETE h"
        query_bridge = "MATCH (u:User {id: $user_id})-[:HAS_BRIDGE]->(b:AnticipatoryBridge) DETACH DELETE b"
        query_profile = "MATCH (u:User {id: $user_id}) REMOVE u.cognitive_profile_json"
        try:
            with self.driver.session() as session:
                session.run(query_turns, user_id=user_id)
                session.run(query_learned, user_id=user_id)
                session.run(query_misc, user_id=user_id)
                session.run(query_sess, user_id=user_id)
                session.run(query_handover, user_id=user_id)
                session.run(query_bridge, user_id=user_id)
                session.run(query_profile, user_id=user_id)
                print(f"[Neo4j] [+] Successfully reset data for user: {user_id}")
        except Exception as e:
            print(f"[Neo4j] [!] reset_user_data Error: {e}")

    def _offline_prereq_bfs(self, target_concept: str, max_depth: int) -> set[str]:
        found: set[str] = set()
        frontier: set[str] = {target_concept}
        for _ in range(max_depth):
            nxt: set[str] = set()
            for e in self._edges_store():
                if e.get("relation") == "PREREQUISITE_OF" and e.get("target") in frontier:
                    src = str(e.get("source") or "").strip()
                    if src and src != target_concept and src not in found:
                        found.add(src)
                        nxt.add(src)
            if not nxt:
                break
            frontier = nxt
        return found

    def get_batch_prerequisites(
        self,
        concept_ids: List[str],
        user_id: str = "guest_01",
    ) -> Dict[str, Dict[str, List[str]]]:
        """Resolve 1..3 hop learned and 1..2 hop unlearned prerequisites for many concepts in a single UNWIND query."""
        unique_ids = list(dict.fromkeys(str(c).strip() for c in (concept_ids or []) if str(c).strip()))
        out: Dict[str, Dict[str, List[str]]] = {
            cid: {"learned": [], "unlearned": []} for cid in unique_ids
        }
        if not unique_ids:
            return out

        if not self._is_available():
            learned_set = self._learned_store().get(user_id, set())
            rev_adj: Dict[str, List[str]] = {}
            for e in self._edges_store():
                if e.get("relation") == "PREREQUISITE_OF":
                    src = str(e.get("source") or "").strip()
                    tgt = str(e.get("target") or "").strip()
                    if src and tgt and src != tgt:
                        rev_adj.setdefault(tgt, []).append(src)

            def _bfs(start: str, depth: int) -> set[str]:
                visited: set[str] = set()
                frontier: set[str] = {start}
                for _ in range(depth):
                    nxt: set[str] = set()
                    for node in frontier:
                        for parent in rev_adj.get(node, ()):
                            if parent != start and parent not in visited:
                                visited.add(parent)
                                nxt.add(parent)
                    if not nxt:
                        break
                    frontier = nxt
                return visited

            for cid in unique_ids:
                p3 = _bfs(cid, 3)
                p2 = _bfs(cid, 2)
                out[cid] = {
                    "learned": sorted(p3 & learned_set),
                    "unlearned": sorted(p2 - learned_set),
                }
            return out

        cypher = """
        UNWIND $concept_ids AS cid
        OPTIONAL MATCH (u:User {id: $user_id})
        OPTIONAL MATCH (target:Concept {id: cid})
        OPTIONAL MATCH (p1:Concept)-[:PREREQUISITE_OF*1..3]->(target)
        WHERE u IS NOT NULL AND (u)-[:HAS_LEARNED]->(p1) AND p1.id <> cid
        OPTIONAL MATCH (p2:Concept)-[:PREREQUISITE_OF*1..2]->(target)
        WHERE (u IS NULL OR NOT (u)-[:HAS_LEARNED]->(p2)) AND p2.id <> cid
        RETURN cid AS concept_id,
               [x IN collect(DISTINCT p1.id) WHERE x IS NOT NULL] AS learned,
               [x IN collect(DISTINCT p2.id) WHERE x IS NOT NULL] AS unlearned
        """
        try:
            with self.driver.session() as session:
                res = session.run(cypher, concept_ids=unique_ids, user_id=user_id)
                for rec in res:
                    cid = str(rec.get("concept_id") or "")
                    if cid in out:
                        learned_list = sorted(str(x) for x in (rec.get("learned") or []) if x)
                        learned_set = set(learned_list)
                        unlearned_list = sorted(
                            str(x) for x in (rec.get("unlearned") or []) if x and str(x) not in learned_set
                        )
                        out[cid] = {"learned": learned_list, "unlearned": unlearned_list}
                return out
        except Exception as exc:
            print(f"[Neo4j] [!] get_batch_prerequisites Error: {exc}")
            return out

    def get_unlearned_prerequisites(self, target_concept: str, max_depth: int = 2, user_id: str = "guest_01") -> List[str]:
        if not self._is_available():
            prereqs = self._offline_prereq_bfs(target_concept, max_depth)
            learned = self._learned_store().get(user_id, set())
            return sorted(prereqs - learned)
        query = f"""
        MATCH (target:Concept {{id: $target_concept}})
        MATCH (prereq:Concept)-[:PREREQUISITE_OF*1..{max_depth}]->(target)
        OPTIONAL MATCH (u:User {{id: $user_id}})-[:HAS_LEARNED]->(prereq)
        WITH prereq, u
        WHERE u IS NULL
        RETURN DISTINCT prereq.id AS missing_concept
        """
        try:
            with self.driver.session() as session:
                result = session.run(query, target_concept=target_concept, user_id=user_id)
                return [record["missing_concept"] for record in result]
        except Exception as e:
            print(f"[Neo4j] [!] get_unlearned_prerequisites Error: {e}")
            return []

    def get_learned_prerequisites(self, target_concept: str, max_depth: int = 3, user_id: str = "guest_01") -> List[str]:
        if not self._is_available():
            prereqs = self._offline_prereq_bfs(target_concept, max_depth)
            learned = self._learned_store().get(user_id, set())
            return sorted(prereqs & learned)
        query = f"""
        MATCH (target:Concept {{id: $target_concept}})
        MATCH (prereq:Concept)-[:PREREQUISITE_OF*1..{max_depth}]->(target)
        MATCH (u:User {{id: $user_id}})-[:HAS_LEARNED]->(prereq)
        RETURN DISTINCT prereq.id AS learned_concept
        """
        try:
            with self.driver.session() as session:
                result = session.run(query, target_concept=target_concept, user_id=user_id)
                return [record["learned_concept"] for record in result]
        except Exception as e:
            print(f"[Neo4j] [!] get_learned_prerequisites Error: {e}")
            return []

    def get_concept_subgraph(self, target_concept: str, max_depth: int = 1) -> Dict[str, List[str]]:
        if not self._is_available():
            prereqs = sorted(self._offline_prereq_bfs(target_concept, max_depth))
            leads = sorted({
                str(e.get("target"))
                for e in self._edges_store()
                if e.get("relation") == "PREREQUISITE_OF" and e.get("source") == target_concept
            })
            related = sorted({
                str(e.get("target") if e.get("source") == target_concept else e.get("source"))
                for e in self._edges_store()
                if e.get("relation") == "RELATES_TO" and target_concept in {e.get("source"), e.get("target")}
            })
            return {"prerequisites": prereqs, "leads_to": leads, "related_concepts": related}
        query = f"""
        MATCH (target:Concept {{id: $target_concept}})
        OPTIONAL MATCH (prereq:Concept)-[:PREREQUISITE_OF*1..{max_depth}]->(target)
        OPTIONAL MATCH (target)-[:PREREQUISITE_OF*1..{max_depth}]->(leads_to:Concept)
        OPTIONAL MATCH (target)-[:RELATES_TO]-(related:Concept)
        RETURN 
            collect(DISTINCT prereq.id) AS prerequisites,
            collect(DISTINCT leads_to.id) AS leads_to,
            collect(DISTINCT related.id) AS related_concepts
        """
        try:
            with self.driver.session() as session:
                result = session.run(query, target_concept=target_concept).single()
                prereqs = [p for p in result["prerequisites"] if p is not None] if result and result[
                    "prerequisites"] else []
                leads = [l for l in result["leads_to"] if l is not None] if result and result["leads_to"] else []
                related = [r for r in result["related_concepts"] if r is not None] if result and result[
                    "related_concepts"] else []
                return {
                    "prerequisites": prereqs,
                    "leads_to": leads,
                    "related_concepts": related
                }
        except Exception as e:
            print(f"[Neo4j] [!] get_concept_subgraph Error: {e}")
            return {"prerequisites": [], "leads_to": [], "related_concepts": []}

    def get_graph_context(self, node_names: List[str], search_mode: str = "search") -> List[Dict[str, str]]:
        """
        - Reason: Dual-mode graph traversal for different cognitive tasks (Learning vs. Q&A).
        """
        if not node_names:
            return []
        if not self._is_available():
            target_set = set(node_names)
            concepts = self._concepts_store()
            out: List[Dict[str, str]] = []
            for e in self._edges_store():
                src, tgt, rel = e["source"], e["target"], e["relation"]
                if (search_mode == "semi_search" and tgt in target_set) or (
                    search_mode != "semi_search" and (src in target_set or tgt in target_set)
                ):
                    out.append({
                        "source": src,
                        "source_desc": concepts.get(src, {}).get("description", ""),
                        "relation": rel,
                        "target": tgt,
                        "target_desc": concepts.get(tgt, {}).get("description", ""),
                    })
            return out

        if search_mode == "semi_search":
            query = """
            MATCH (m)-[r]->(n)
            WHERE n.id IN $node_names
            RETURN DISTINCT 
                m.id AS source, m.description AS source_desc,
                type(r) AS relation, 
                n.id AS target, n.description AS target_desc
            """
        else:
            query = """
            MATCH p=(n)-[*1..2]-(m)
            WHERE n.id IN $node_names
            UNWIND relationships(p) AS r
            WITH DISTINCT r
            RETURN 
                startNode(r).id AS source, startNode(r).description AS source_desc,
                type(r) AS relation, 
                endNode(r).id AS target, endNode(r).description AS target_desc
            """

        try:
            with self.driver.session() as session:
                results = session.run(query, node_names=node_names)
                return [
                    {
                        "source": record["source"], 
                        "source_desc": record["source_desc"],
                        "relation": record["relation"], 
                        "target": record["target"],
                        "target_desc": record["target_desc"]
                    } for record in results
                ]
        except Exception as e:
            print(f"[!] Neo4j Query Error: {e}")
            return []

    def _fetch_visual_graph_offline(self, user_id: str, params: Dict[str, Any], label: str) -> Dict[str, List[Dict[str, Any]]]:
        concepts = self._concepts_store()
        learned_set = self._learned_store().get(user_id, set())
        misc_store = self._misconceptions_store()
        loc_filter = params.get("loc")
        prefix = params.get("prefix")
        prefixes = params.get("prefixes")

        def matches(c_dict: Dict[str, Any]) -> bool:
            locs = c_dict.get("source_locators") or []
            if loc_filter:
                return loc_filter in locs
            if prefixes:
                return any(str(l).startswith(p) for l in locs for p in prefixes)
            if prefix:
                return any(str(l).startswith(prefix) for l in locs)
            return True

        matched_ids = {cid for cid, c in concepts.items() if matches(c)}
        fsrs_store = self._fsrs_store()
        now_ms = int(time.time() * 1000)
        nodes: List[Dict[str, Any]] = []
        for cid in matched_ids:
            c = concepts[cid]
            canon = str(c.get("canonical_name") or cid)
            aliases = list(c.get("aliases") or [])
            d_label = self._pick_display_label(canon, str(c.get("display_label") or ""), aliases)
            misc_detail = misc_store.get((user_id, cid), "")
            card = fsrs_store.get((user_id, cid))
            is_learned = cid in learned_set
            r_pct: Optional[int] = None
            next_ms: Optional[int] = None
            if card is not None:
                r_pct = int(round(compute_retrievability(float(card.get("stability", 3.173) or 3.173), int(card.get("last_review_ms", now_ms) or now_ms), now_ms=now_ms) * 100))
                next_ms = int(card.get("next_review_ms", now_ms) or now_ms)
            elif is_learned:
                r_pct = 90
                next_ms = now_ms
            nodes.append({
                "id": cid,
                "label": d_label,
                "display_label": d_label,
                "title": c.get("description") or "",
                "type": c.get("type") or "concept",
                "learned": is_learned,
                "is_main": bool(c.get("is_main", False)),
                "canonical_name": canon,
                "aliases": aliases,
                "has_misconception": bool(misc_detail),
                "misconception_detail": misc_detail,
                "is_paused_target": False,
                "paused_question": "",
                "retrievability": r_pct,
                "next_review_ms": next_ms,
            })

        edges: List[Dict[str, Any]] = []
        seen_edges = set()
        for e in self._edges_store():
            src, tgt, rel = e["source"], e["target"], e["relation"]
            if src in matched_ids and tgt in matched_ids:
                ek = tuple(sorted([src, tgt])) + (rel,)
                if ek not in seen_edges:
                    edges.append({"source": src, "target": tgt, "label": rel})
                    seen_edges.add(ek)
        return {"nodes": nodes, "edges": edges}

    def _fetch_visual_graph(
        self,
        user_id: str,
        c_where: str,
        other_where: str,
        params: Dict[str, Any],
        label: str,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Shared Cypher query and node/edge formatting for visual graph scopes (with bilingual display_label)."""
        if not self._is_available():
            return self._fetch_visual_graph_offline(user_id, params, label)

        query = f"""
        MATCH (c:Concept)
        WHERE {c_where}
        OPTIONAL MATCH (c)-[r:PREREQUISITE_OF|RELATES_TO|PART_OF|DESCRIBES|VERSUS|EXEMPLIFIES|APPLIED_IN]->(other:Concept)
        WHERE {other_where}
        OPTIONAL MATCH (u1:User {{id: $user_id}})-[h:HAS_LEARNED]->(c)
        OPTIONAL MATCH (u2:User {{id: $user_id}})-[misc:HAS_MISCONCEPTION]->(c)
        OPTIONAL MATCH (u3:User {{id: $user_id}})-[:ACTIVE_SESSION]->(sess:LessonSession {{status: 'WAITING_SOCRATIC'}})-[:PAUSED_AT]->(c)
        RETURN 
            c.id as id, 
            c.description as description, 
            c.type as type, 
            c.is_main as is_main,
            c.canonical_name as canonical_name,
            c.display_label as display_label,
            c.aliases as aliases,
            h IS NOT NULL as learned,
            h.fsrs_json as fsrs_json,
            misc IS NOT NULL as has_misconception,
            coalesce(misc.detail, '') as misconception_detail,
            misc.fsrs_json as misc_fsrs_json,
            sess IS NOT NULL as is_paused_target,
            coalesce(sess.pending_question, '') as paused_question,
            collect({{target: other.id, type: type(r)}}) as relations
        """
        nodes = []
        edges = []
        seen_edges = set()
        fsrs_store = self._fsrs_store()
        now_ms = int(time.time() * 1000)

        try:
            with self.driver.session() as session:
                result = session.run(query, user_id=user_id, **params)
                for record in result:
                    canon = record.get("canonical_name") or record["id"]
                    aliases = record.get("aliases") or []
                    d_label = self._pick_display_label(
                        str(canon),
                        str(record.get("display_label") or ""),
                        list(aliases),
                    )
                    card = fsrs_store.get((user_id, str(record["id"])))
                    raw_fsrs = record.get("fsrs_json") or record.get("misc_fsrs_json")
                    if card is None and raw_fsrs:
                        try:
                            card = json.loads(str(raw_fsrs))
                        except Exception:
                            card = None
                    r_pct: Optional[int] = None
                    next_ms: Optional[int] = None
                    if isinstance(card, dict):
                        r_pct = int(round(compute_retrievability(float(card.get("stability", 3.173) or 3.173), int(card.get("last_review_ms", now_ms) or now_ms), now_ms=now_ms) * 100))
                        next_ms = int(card.get("next_review_ms", now_ms) or now_ms)
                    elif record["learned"]:
                        r_pct = 90
                        next_ms = now_ms
                    nodes.append({
                        "id": record["id"],
                        "label": d_label,
                        "display_label": d_label,
                        "title": record["description"],
                        "type": record["type"],
                        "learned": record["learned"],
                        "is_main": record["is_main"] or False,
                        "canonical_name": canon,
                        "aliases": aliases,
                        "has_misconception": bool(record.get("has_misconception", False)),
                        "misconception_detail": record.get("misconception_detail") or "",
                        "is_paused_target": bool(record.get("is_paused_target", False)),
                        "paused_question": record.get("paused_question") or "",
                        "retrievability": r_pct,
                        "next_review_ms": next_ms,
                    })

                    for rel in record["relations"]:
                        if rel["target"]:
                            edge_key = tuple(sorted([record["id"], rel["target"]])) + (rel["type"],)
                            if edge_key not in seen_edges:
                                edges.append({
                                    "source": record["id"],
                                    "target": rel["target"],
                                    "label": rel["type"],
                                })
                                seen_edges.add(edge_key)

                return {"nodes": nodes, "edges": edges}
        except Exception as e:
            print(f"[!] Neo4j {label} Error: {e}")
            return {"nodes": [], "edges": []}

    def get_visual_graph(self, user_id: str, locator: str) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch all concepts belonging to a specific source locator and their relationships."""
        return self._fetch_visual_graph(
            user_id=user_id,
            c_where="$loc IN c.source_locators",
            other_where="$loc IN other.source_locators",
            params={"loc": locator},
            label="get_visual_graph",
        )

    def get_global_visual_graph(self, user_id: str, file_name: str) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch all concepts belonging to an entire file (all chapters/sections)."""
        return self._fetch_visual_graph(
            user_id=user_id,
            c_where="any(loc IN c.source_locators WHERE loc STARTS WITH $prefix)",
            other_where="any(loc IN other.source_locators WHERE loc STARTS WITH $prefix)",
            params={"prefix": f"{file_name}::"},
            label="get_global_visual_graph",
        )

    def get_course_visual_graph(
        self,
        user_id: str,
        doc_ids: List[str],
        chapter_name: Optional[str] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch unified concepts and relations spanning all files (or one chapter) inside a Course Workspace."""
        clean_docs = [str(d).strip() for d in (doc_ids or []) if str(d).strip()]
        if not clean_docs:
            return {"nodes": [], "edges": []}
        clean_chap = str(chapter_name or "").strip()
        prefixes = [f"{d}::{clean_chap}::" for d in clean_docs] if clean_chap else [f"{d}::" for d in clean_docs]
        return self._fetch_visual_graph(
            user_id=user_id,
            c_where="any(p IN $prefixes WHERE any(loc IN c.source_locators WHERE loc STARTS WITH p))",
            other_where="any(p IN $prefixes WHERE any(loc IN other.source_locators WHERE loc STARTS WITH p))",
            params={"prefixes": prefixes},
            label="get_course_visual_graph",
        )

    def get_chapter_visual_graph(self, user_id: str, file_name: str, chapter_name: str) -> Dict[str, List[Dict[str, Any]]]:
        """Fetch all concepts belonging to a specific chapter within a file."""
        return self._fetch_visual_graph(
            user_id=user_id,
            c_where="any(loc IN c.source_locators WHERE loc STARTS WITH $prefix)",
            other_where="any(loc IN other.source_locators WHERE loc STARTS WITH $prefix)",
            params={"prefix": f"{file_name}::{chapter_name}::"},
            label="get_chapter_visual_graph",
        )

    def get_recent_history(
        self,
        user_id: str,
        limit: int = 5,
        allowed_files: Optional[List[str]] = None,
        global_only: bool = False,
    ) -> List[Dict]:
        """Fetches the N most recent chat summaries filtered by workspace/global scope."""
        safe_limit = max(1, int(limit or 5))
        if not self._is_available():
            with self._get_snapshot_lock():
                raw = list(self._turns_store().get(user_id, []))
            if global_only:
                raw = [t for t in raw if not str(t.get("file") or "").strip()]
            elif allowed_files is not None:
                allowed_set = {str(f or "").strip() for f in allowed_files}
                raw = [t for t in raw if str(t.get("file") or "").strip() in allowed_set]
            return raw[-safe_limit:]

        if global_only:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            WHERE coalesce(t.file, '') = ''
            RETURN t.id AS id, t.raw_query AS query, t.summary AS summary
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {"user_id": user_id, "limit": safe_limit}
        elif allowed_files is not None:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            WHERE coalesce(t.file, '') IN $allowed_files
            RETURN t.id AS id, t.raw_query AS query, t.summary AS summary
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {"user_id": user_id, "allowed_files": list(allowed_files), "limit": safe_limit}
        else:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            RETURN t.id AS id, t.raw_query AS query, t.summary AS summary
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {"user_id": user_id, "limit": safe_limit}
        with self.driver.session() as session:
            result = session.run(cypher, **params)
            return [{"id": r["id"], "query": r["query"], "summary": r["summary"]} for r in result][::-1]

    def get_raw_chat_turns(self, turn_ids: List[str]) -> List[Dict]:
        """Fetches raw data when LLM Router requests it."""
        if not turn_ids:
            return []
        if not self._is_available():
            id_set = set(turn_ids)
            out: List[Dict[str, Any]] = []
            with self._get_snapshot_lock():
                for turns in self._turns_store().values():
                    for t in turns:
                        if t.get("id") in id_set:
                            out.append({"id": t["id"], "query": t["query"], "answer": t.get("raw_answer", "")})
            return out
        cypher = """
        MATCH (t:ChatTurn) WHERE t.id IN $turn_ids
        RETURN t.id AS id, t.raw_query AS query, t.raw_answer AS answer
        """
        with self.driver.session() as session:
            result = session.run(cypher, turn_ids=turn_ids)
            return [{"id": r["id"], "query": r["query"], "answer": r["answer"]} for r in result]

    def get_raw_chat_turns_by_user(self, user_id: str) -> List[Dict]:
        if not self._is_available():
            with self._get_snapshot_lock():
                return [
                    {"id": t["id"], "query": t["query"], "answer": t.get("raw_answer", "")}
                    for t in self._turns_store().get(user_id, [])
                ]
        cypher = """
        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
        RETURN t.id AS id, t.raw_query AS query, t.raw_answer AS answer
        ORDER BY t.timestamp ASC
        """
        with self.driver.session() as session:
            result = session.run(cypher, user_id=user_id)
            return [{"id": r["id"], "query": r["query"], "answer": r["answer"]} for r in result]

    def get_file_learning_progress(self, user_id: str, file_name: str) -> Dict[str, Any]:
        """Calculates learning progress for a specific file."""
        prefix = f"{file_name}::"
        if not self._is_available():
            file_ids = {
                cid
                for cid, c in self._concepts_store().items()
                if any(str(loc).startswith(prefix) for loc in (c.get("source_locators") or []))
            }
            total = len(file_ids)
            learned = len(file_ids & self._learned_store().get(user_id, set()))
            percent = (float(learned) / total * 100.0) if total > 0 else 0.0
            return {"total": total, "learned": learned, "percent": percent}
        query = """
        MATCH (c:Concept)
        WHERE any(loc IN c.source_locators WHERE loc STARTS WITH $prefix)
        WITH count(c) as total
        OPTIONAL MATCH (u:User {id: $user_id})-[h:HAS_LEARNED]->(c2:Concept)
        WHERE any(loc IN c2.source_locators WHERE loc STARTS WITH $prefix)
        WITH total, count(h) as learned
        RETURN total, learned, 
               CASE WHEN total > 0 THEN (toFloat(learned) / total) * 100 ELSE 0 END as percent
        """
        try:
            with self.driver.session() as session:
                result = session.run(query, prefix=prefix, user_id=user_id).single()
                if result:
                    return {
                        "total": result["total"],
                        "learned": result["learned"],
                        "percent": result["percent"]
                    }
                return {"total": 0, "learned": 0, "percent": 0}
        except Exception as e:
            print(f"[!] Neo4j get_file_learning_progress Error: {e}")
            return {"total": 0, "learned": 0, "percent": 0}

    def get_multi_file_learning_progress(self, user_id: str, doc_ids: List[str]) -> Dict[str, Any]:
        """Calculate deduplicated concept mastery progress across all files in a Course Workspace."""
        clean_docs = [str(d).strip() for d in (doc_ids or []) if str(d).strip()]
        if not clean_docs:
            return {"total": 0, "learned": 0, "percent": 0.0}
        prefixes = [f"{d}::" for d in clean_docs]
        if not self._is_available():
            file_ids = {
                cid
                for cid, c in self._concepts_store().items()
                if any(str(loc).startswith(p) for loc in (c.get("source_locators") or []) for p in prefixes)
            }
            total = len(file_ids)
            learned = len(file_ids & self._learned_store().get(user_id, set()))
            percent = (float(learned) / total * 100.0) if total > 0 else 0.0
            return {"total": total, "learned": learned, "percent": percent}
        query = """
        MATCH (c:Concept)
        WHERE any(p IN $prefixes WHERE any(loc IN c.source_locators WHERE loc STARTS WITH p))
        WITH count(DISTINCT c) AS total
        OPTIONAL MATCH (u:User {id: $user_id})-[h:HAS_LEARNED]->(c2:Concept)
        WHERE any(p IN $prefixes WHERE any(loc IN c2.source_locators WHERE loc STARTS WITH p))
        WITH total, count(DISTINCT c2) AS learned
        RETURN total, learned,
               CASE WHEN total > 0 THEN (toFloat(learned) / total) * 100 ELSE 0 END AS percent
        """
        try:
            with self.driver.session() as session:
                result = session.run(query, prefixes=prefixes, user_id=user_id).single()
                if result:
                    return {
                        "total": result["total"],
                        "learned": result["learned"],
                        "percent": result["percent"],
                    }
        except Exception as e:
            print(f"[!] Neo4j get_multi_file_learning_progress Error: {e}")
        return {"total": 0, "learned": 0, "percent": 0.0}

    def save_chat_turn(self, user_id: str, turn_id: str, query: str, raw_answer: str, summary: str, concept_ids: list = None, target_file: str = "", target_section: str = ""):
        """Persists Episodic Memory in Neo4j (with offline store fallback)."""
        now_ms = int(time.time() * 1000)
        with self._get_snapshot_lock():
            self._turns_store().setdefault(user_id, []).append({
                "id": turn_id,
                "query": query,
                "raw_answer": raw_answer,
                "summary": summary,
                "file": target_file,
                "section": target_section,
                "timestamp": now_ms,
            })
            self._save_local_snapshot()
        if not self._is_available():
            return
        cypher = """
        MERGE (u:User {id: $user_id})
        CREATE (t:ChatTurn {
            id: $turn_id, 
            raw_query: $query, 
            raw_answer: $raw_answer, 
            summary: $summary, 
            file: $target_file,
            section: $target_section,
            timestamp: timestamp()
        })
        MERGE (u)-[:HAS_TURN]->(t)
        
        WITH t, u
        MATCH (u)-[:HAS_TURN]->(prev:ChatTurn)
        WHERE prev.id <> t.id
        WITH t, prev ORDER BY prev.timestamp DESC LIMIT 1
        MERGE (prev)-[:NEXT_TURN]->(t)
        """
        with self.driver.session() as session:
            session.run(cypher, parameters={"user_id": user_id, "turn_id": turn_id, "query": query, "raw_answer": raw_answer, "summary": summary, "target_file": target_file, "target_section": target_section})
            
            if concept_ids:
                link_cypher = """
                MATCH (t:ChatTurn {id: $turn_id})
                MERGE (c:Concept {id: $concept_id})
                MERGE (t)-[:DISCUSSED]->(c)
                """
                for cid in concept_ids:
                    if cid and str(cid).strip():
                        session.run(link_cypher, turn_id=turn_id, concept_id=str(cid).strip())

    def get_history_by_section(self, user_id: str, target_file: str, target_section: str, limit: int = 50) -> List[Dict]:
        if not self._is_available():
            with self._get_snapshot_lock():
                filtered = [
                    {"query": t["query"], "answer": t["raw_answer"]}
                    for t in self._turns_store().get(user_id, [])
                    if t.get("file") == target_file and t.get("section") == target_section
                ]
            return filtered[-limit:]

        cypher = """
        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
        WHERE t.file = $target_file AND t.section = $target_section
        RETURN t.raw_query AS query, t.raw_answer AS answer
        ORDER BY t.timestamp DESC LIMIT $limit
        """
        with self.driver.session() as session:
            result = session.run(cypher, user_id=user_id, target_file=target_file, target_section=target_section,
                                 limit=limit)
            return [{"query": r["query"], "answer": r["answer"]} for r in result][::-1]

    def get_chat_history(
        self,
        user_id: str = "guest_01",
        target_file: str = "",
        target_section: str = "",
        limit: int = 50,
        allowed_files: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve persisted cross-day chat & lecture turns scoped by document/course and optional section."""
        safe_limit = max(1, min(int(limit or 50), 200))
        clean_file = str(target_file or "").strip()
        clean_sec = str(target_section or "").strip()
        allowed_set = (
            {str(f or "").strip() for f in allowed_files if str(f or "").strip()}
            if allowed_files is not None
            else None
        )

        if not self._is_available():
            with self._get_snapshot_lock():
                raw_turns = list(self._turns_store().get(user_id, []))
            matched: List[Dict[str, Any]] = []
            for t in raw_turns:
                t_file = str(t.get("file") or "").strip()
                t_sec = str(t.get("section") or "").strip()
                if allowed_set is not None and not clean_sec:
                    if t_file not in allowed_set:
                        continue
                elif clean_file:
                    if allowed_set is not None:
                        if t_file not in allowed_set:
                            continue
                    elif t_file != clean_file:
                        continue
                    if clean_sec and t_sec not in {clean_sec, ""}:
                        continue
                else:
                    if t_file != "":
                        continue
                matched.append({
                    "id": str(t.get("id") or ""),
                    "query": str(t.get("query") or ""),
                    "answer": str(t.get("raw_answer") or t.get("answer") or ""),
                    "summary": str(t.get("summary") or ""),
                    "file": t_file,
                    "section": t_sec,
                    "timestamp": t.get("timestamp"),
                })
            return matched[-safe_limit:]

        if allowed_set is not None and not clean_sec:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            WHERE coalesce(t.file, '') IN $allowed_files
            RETURN t.id AS id,
                   coalesce(t.raw_query, '') AS query,
                   coalesce(t.raw_answer, '') AS answer,
                   coalesce(t.summary, '') AS summary,
                   coalesce(t.file, '') AS file,
                   coalesce(t.section, '') AS section,
                   t.timestamp AS timestamp
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {
                "user_id": user_id,
                "allowed_files": sorted(allowed_set),
                "limit": safe_limit,
            }
        elif clean_file:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            WHERE coalesce(t.file, '') = $target_file
              AND ($target_section = '' OR coalesce(t.section, '') = $target_section OR coalesce(t.section, '') = '')
            RETURN t.id AS id,
                   coalesce(t.raw_query, '') AS query,
                   coalesce(t.raw_answer, '') AS answer,
                   coalesce(t.summary, '') AS summary,
                   coalesce(t.file, '') AS file,
                   coalesce(t.section, '') AS section,
                   t.timestamp AS timestamp
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {
                "user_id": user_id,
                "target_file": clean_file,
                "target_section": clean_sec,
                "limit": safe_limit,
            }
        else:
            cypher = """
            MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
            WHERE coalesce(t.file, '') = ''
            RETURN t.id AS id,
                   coalesce(t.raw_query, '') AS query,
                   coalesce(t.raw_answer, '') AS answer,
                   coalesce(t.summary, '') AS summary,
                   coalesce(t.file, '') AS file,
                   coalesce(t.section, '') AS section,
                   t.timestamp AS timestamp
            ORDER BY t.timestamp DESC LIMIT $limit
            """
            params = {"user_id": user_id, "limit": safe_limit}

        try:
            with self.driver.session() as session:
                result = session.run(cypher, **params)
                rows = [
                    {
                        "id": str(r["id"] or ""),
                        "query": str(r["query"] or ""),
                        "answer": str(r["answer"] or ""),
                        "summary": str(r["summary"] or ""),
                        "file": str(r["file"] or ""),
                        "section": str(r["section"] or ""),
                        "timestamp": r["timestamp"],
                    }
                    for r in result
                ]
                return rows[::-1]
        except Exception as e:
            print(f"[Neo4j] [!] get_chat_history Error: {e}")
            return []

    def delete_chat_history(
        self,
        user_id: str = "guest_01",
        target_file: str = "",
        target_section: str = "",
        allowed_files: Optional[List[str]] = None,
    ) -> List[str]:
        """Delete ChatTurn records scoped by user/file/course/section while preserving HAS_LEARNED, FSRS, and LessonSession."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        clean_file = str(target_file or "").strip()
        clean_sec = str(target_section or "").strip()
        allowed_set = (
            {str(f or "").strip() for f in allowed_files if str(f or "").strip()}
            if allowed_files is not None
            else None
        )

        deleted_ids: List[str] = []
        retained_turns: List[Dict[str, Any]] = []
        with self._get_snapshot_lock():
            for t in self._turns_store().get(clean_uid, []):
                t_file = str(t.get("file") or "").strip()
                t_sec = str(t.get("section") or "").strip()
                if allowed_set is not None and not clean_sec:
                    matches = t_file in allowed_set
                elif clean_file:
                    matches = t_file == clean_file and (not clean_sec or t_sec == clean_sec or t_sec == "")
                else:
                    matches = t_file == ""
                if matches:
                    tid = str(t.get("id") or "").strip()
                    if tid:
                        deleted_ids.append(tid)
                else:
                    retained_turns.append(t)

            if retained_turns:
                self._turns_store()[clean_uid] = retained_turns
            else:
                self._turns_store().pop(clean_uid, None)

        if self._is_available():
            try:
                with self.driver.session() as session:
                    if allowed_set is not None and not clean_sec:
                        fetch_q = """
                        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
                        WHERE coalesce(t.file, '') IN $allowed_files
                        WITH t, t.id AS tid
                        DETACH DELETE t
                        RETURN tid
                        """
                        res = session.run(fetch_q, user_id=clean_uid, allowed_files=sorted(allowed_set))
                    elif clean_file:
                        fetch_q = """
                        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
                        WHERE coalesce(t.file, '') = $target_file
                          AND ($target_section = '' OR coalesce(t.section, '') = $target_section OR coalesce(t.section, '') = '')
                        WITH t, t.id AS tid
                        DETACH DELETE t
                        RETURN tid
                        """
                        res = session.run(fetch_q, user_id=clean_uid, target_file=clean_file, target_section=clean_sec)
                    else:
                        fetch_q = """
                        MATCH (u:User {id: $user_id})-[:HAS_TURN]->(t:ChatTurn)
                        WHERE coalesce(t.file, '') = ''
                        WITH t, t.id AS tid
                        DETACH DELETE t
                        RETURN tid
                        """
                        res = session.run(fetch_q, user_id=clean_uid)
                    for r in res:
                        tid = str(r["tid"] or "").strip()
                        if tid and tid not in deleted_ids:
                            deleted_ids.append(tid)
            except Exception as exc:
                print(f"[Neo4j] [!] delete_chat_history Error: {exc}")

        self._save_local_snapshot()
        return deleted_ids

    def delete_source(self, source_name: str) -> None:
        """Removes all knowledge graph nodes, active sessions, and chat turns associated with a file."""
        prefix = f"{source_name}::"
        with self._get_snapshot_lock():
            for key in [k for k, v in self._sessions_store().items() if v.get("file") == source_name or f"::{source_name}::" in k]:
                self._sessions_store().pop(key, None)
            for key in [k for k in self._bridges_store() if k[1] == source_name]:
                self._bridges_store().pop(key, None)
            for key in [k for k in self._handovers_store() if isinstance(k, str) and (k.endswith(f"::{source_name}") or f"::{source_name}::" in k)]:
                self._handovers_store().pop(key, None)
            for cid in list(self._concepts_store().keys()):
                c = self._concepts_store()[cid]
                locs = [loc for loc in (c.get("source_locators") or []) if not str(loc).startswith(prefix)]
                if locs:
                    c["source_locators"] = locs
                else:
                    self._concepts_store().pop(cid, None)
            self._memory_edges = [
                e for e in self._edges_store()
                if not str(e.get("locator") or "").startswith(prefix)
            ]
            self._save_local_snapshot()

        if not self._is_available():
            return
        with self.driver.session() as session:
            session.run("MATCH (t:ChatTurn {file: $source}) DETACH DELETE t", source=source_name)
            session.run("MATCH (s:LessonSession {file: $source}) DETACH DELETE s", source=source_name)
            session.run("MATCH (h:SectionHandover {file: $source}) DETACH DELETE h", source=source_name)
            session.run("MATCH (b:AnticipatoryBridge {file: $source}) DETACH DELETE b", source=source_name)
            session.run("""
            MATCH (n:Concept)
            WHERE any(loc IN n.source_locators WHERE loc STARTS WITH $prefix)
            SET n.source_locators = [loc IN n.source_locators WHERE NOT loc STARTS WITH $prefix]
            """, prefix=prefix)
            session.run("""
            MATCH (n:Concept)
            WHERE size(n.source_locators) = 0
            DETACH DELETE n
            """)
            print(f"[*] Cleaned up Neo4j for source: {source_name}")

    def get_all_concepts(self) -> List[Dict[str, Any]]:
        """Retrieve all concept nodes with canonical_name, display_label, aliases, and metadata."""
        if not self._is_available():
            return [
                {
                    "name": c.get("canonical_name") or c.get("id", ""),
                    "canonical_name": c.get("canonical_name") or c.get("id", ""),
                    "display_label": self._pick_display_label(
                        str(c.get("canonical_name") or c.get("id", "")),
                        str(c.get("display_label") or ""),
                        list(c.get("aliases") or []),
                    ),
                    "aliases": list(c.get("aliases") or []),
                    "description": c.get("description") or "",
                    "type": c.get("type") or "concept",
                    "source_locators": list(c.get("source_locators") or []),
                }
                for c in self._concepts_store().values()
            ]
        query = """
        MATCH (c:Concept)
        RETURN 
            c.id AS id,
            coalesce(c.canonical_name, c.id) AS canonical_name,
            coalesce(c.display_label, '') AS display_label,
            coalesce(c.aliases, []) AS aliases,
            coalesce(c.description, '') AS description,
            coalesce(c.type, 'concept') AS type,
            coalesce(c.source_locators, []) AS source_locators
        """
        try:
            with self.driver.session() as session:
                result = session.run(query)
                out = []
                for record in result:
                    canon = record["canonical_name"]
                    aliases = record["aliases"] or []
                    d_label = self._pick_display_label(canon, str(record.get("display_label") or ""), list(aliases))
                    out.append({
                        "name": canon,
                        "canonical_name": canon,
                        "display_label": d_label,
                        "aliases": aliases,
                        "description": record["description"] or "",
                        "type": record["type"] or "concept",
                        "source_locators": record["source_locators"] or [],
                    })
                return out
        except Exception as e:
            print(f"[Neo4j] [!] get_all_concepts Error: {e}")
            return []

    def save_learner_profile(self, user_id: str, profile: Dict[str, Any]) -> None:
        """Persist LearnerCognitiveProfile on (:User) in Neo4j and offline cache."""
        clean_profile = dict(profile or {})
        with self._get_snapshot_lock():
            self._profiles_store()[user_id] = clean_profile
            self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        SET u.cognitive_profile_json = $profile_json,
            u.profile_updated_at = timestamp()
        """
        try:
            with self.driver.session() as session:
                session.run(query, user_id=user_id, profile_json=json.dumps(clean_profile, ensure_ascii=False))
        except Exception as e:
            print(f"[Neo4j] [!] save_learner_profile Error: {e}")

    def get_learner_profile(self, user_id: str) -> Dict[str, Any]:
        """Load LearnerCognitiveProfile from Neo4j or offline cache."""
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})
            RETURN u.cognitive_profile_json AS profile_json
            """
            try:
                with self.driver.session() as session:
                    rec = session.run(query, user_id=user_id).single()
                    if rec and rec.get("profile_json"):
                        parsed = json.loads(rec["profile_json"])
                        if isinstance(parsed, dict):
                            return parsed
            except Exception as e:
                print(f"[Neo4j] [!] get_learner_profile Error: {e}")
        return dict(self._profiles_store().get(user_id) or {})

    def save_section_handover(self, user_id: str, file_name: str, section_title: str, handover: Dict[str, Any]) -> None:
        """Persist a compact SectionHandoverDigest for cross-section rollover."""
        payload = {**handover, "from_section": section_title, "file": file_name}
        key = f"{user_id}::{file_name}"
        with self._get_snapshot_lock():
            bucket = [h for h in self._handovers_store().get(key, []) if h.get("from_section") != section_title]
            bucket.append(payload)
            self._handovers_store()[key] = bucket[-50:]
            self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        MERGE (h:SectionHandover {key: $h_key})
        MERGE (u)-[:HAS_HANDOVER]->(h)
        SET h.file = $file_name,
            h.section = $section_title,
            h.handover_json = $handover_json,
            h.updated_at = timestamp()
        """
        try:
            with self.driver.session() as session:
                session.run(
                    query,
                    user_id=user_id,
                    h_key=f"{user_id}::{file_name}::{section_title}",
                    file_name=file_name,
                    section_title=section_title,
                    handover_json=json.dumps(payload, ensure_ascii=False),
                )
        except Exception as e:
            print(f"[Neo4j] [!] save_section_handover Error: {e}")

    def get_latest_section_handover(
        self,
        user_id: str,
        file_name: str,
        exclude_section: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Return the latest SectionHandoverDigest for a document excluding the target section."""
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:HAS_HANDOVER]->(h:SectionHandover {file: $file_name})
            WHERE h.section <> $exclude_section
            RETURN h.handover_json AS handover_json
            ORDER BY h.updated_at DESC LIMIT 1
            """
            try:
                with self.driver.session() as session:
                    rec = session.run(
                        query,
                        user_id=user_id,
                        file_name=file_name,
                        exclude_section=exclude_section,
                    ).single()
                    if rec and rec.get("handover_json"):
                        parsed = json.loads(rec["handover_json"])
                        if isinstance(parsed, dict):
                            return parsed
            except Exception as e:
                print(f"[Neo4j] [!] get_latest_section_handover Error: {e}")

        bucket = [
            h for h in self._handovers_store().get(f"{user_id}::{file_name}", [])
            if h.get("from_section") != exclude_section
        ]
        return dict(bucket[-1]) if bucket else None

    def list_section_handovers(self, user_id: str, file_name: str) -> List[Dict[str, Any]]:
        """List all persisted SectionHandoverDigest milestones for a user and document in completion order."""
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        clean_file = str(file_name or "").strip()
        if not clean_file:
            return []
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:HAS_HANDOVER]->(h:SectionHandover {file: $file_name})
            RETURN h.handover_json AS handover_json
            ORDER BY coalesce(h.updated_at, 0) ASC
            """
            try:
                with self.driver.session() as session:
                    res = session.run(query, user_id=clean_uid, file_name=clean_file)
                    items: List[Dict[str, Any]] = []
                    for rec in res:
                        raw_json = rec.get("handover_json")
                        if raw_json:
                            parsed = json.loads(raw_json)
                            if isinstance(parsed, dict):
                                items.append(parsed)
                    if items:
                        return items
            except Exception as e:
                print(f"[Neo4j] [!] list_section_handovers Error: {e}")

        return [
            dict(h)
            for h in self._handovers_store().get(f"{clean_uid}::{clean_file}", [])
            if isinstance(h, dict)
        ]

    def save_anticipatory_bridge(self, user_id: str, file_name: str, target_section: str, bridge: Dict[str, Any]) -> None:
        """Persist a sleep-time pre-computed AnticipatoryBridgeNote for 0ms lookup at section start."""
        payload = {**bridge, "file": file_name, "target_section": target_section}
        with self._get_snapshot_lock():
            self._bridges_store()[(user_id, file_name, target_section)] = payload
            self._save_local_snapshot()
        if not self._is_available():
            return
        query = """
        MERGE (u:User {id: $user_id})
        MERGE (b:AnticipatoryBridge {key: $b_key})
        MERGE (u)-[:HAS_BRIDGE]->(b)
        SET b.file = $file_name,
            b.target_section = $target_section,
            b.bridge_json = $bridge_json,
            b.updated_at = timestamp()
        """
        try:
            with self.driver.session() as session:
                session.run(
                    query,
                    user_id=user_id,
                    b_key=f"{user_id}::{file_name}::{target_section}",
                    file_name=file_name,
                    target_section=target_section,
                    bridge_json=json.dumps(payload, ensure_ascii=False),
                )
        except Exception as e:
            print(f"[Neo4j] [!] save_anticipatory_bridge Error: {e}")

    def get_anticipatory_bridge(self, user_id: str, file_name: str, target_section: str) -> Optional[Dict[str, Any]]:
        """Retrieve a pre-computed AnticipatoryBridgeNote in 0ms."""
        if self._is_available():
            query = """
            MATCH (u:User {id: $user_id})-[:HAS_BRIDGE]->(b:AnticipatoryBridge {key: $b_key})
            RETURN b.bridge_json AS bridge_json
            """
            try:
                with self.driver.session() as session:
                    rec = session.run(
                        query,
                        user_id=user_id,
                        b_key=f"{user_id}::{file_name}::{target_section}",
                    ).single()
                    if rec and rec.get("bridge_json"):
                        parsed = json.loads(rec["bridge_json"])
                        if isinstance(parsed, dict):
                            return parsed
            except Exception as e:
                print(f"[Neo4j] [!] get_anticipatory_bridge Error: {e}")

        cached = self._bridges_store().get((user_id, file_name, target_section))
        return dict(cached) if cached is not None else None

    def get_cross_chapter_recall(
        self,
        user_id: str,
        concept_ids: List[str],
        file_name: str = "",
    ) -> Dict[str, Any]:
        """Collect 1-2 hop prerequisite concepts and active learner misconceptions across chapters."""
        clean_ids = [str(c).strip() for c in (concept_ids or []) if str(c).strip()]
        if not self._is_available():
            prereqs: set[str] = set()
            for cid in clean_ids:
                prereqs.update(self._offline_prereq_bfs(cid, max_depth=2))
            ev_store = self._misconception_evidence_store()
            misconceptions = [
                {
                    "concept": cid,
                    "detail": detail,
                    "evidence_quote": str(ev_store.get((user_id, cid), {}).get("evidence_quote") or ""),
                    "source": str(ev_store.get((user_id, cid), {}).get("source") or "chat"),
                }
                for (uid, cid), detail in self._misconceptions_store().items()
                if uid == user_id
            ]
            return {"prerequisites": sorted(prereqs), "misconceptions": misconceptions[:8]}

        prereqs: set[str] = set()
        misconceptions: List[Dict[str, str]] = []
        try:
            with self.driver.session() as session:
                if clean_ids:
                    res = session.run(
                        """
                        MATCH (target:Concept)
                        WHERE target.id IN $ids
                        MATCH (prereq:Concept)-[:PREREQUISITE_OF*1..2]->(target)
                        RETURN DISTINCT prereq.id AS prereq_id
                        """,
                        ids=clean_ids,
                    )
                    for rec in res:
                        if rec.get("prereq_id"):
                            prereqs.add(str(rec["prereq_id"]))

                m_res = session.run(
                    """
                    MATCH (u:User {id: $user_id})-[m:HAS_MISCONCEPTION]->(c:Concept)
                    RETURN c.id AS concept, coalesce(m.detail, '') AS detail,
                           coalesce(m.evidence_quote, '') AS evidence_quote,
                           coalesce(m.source, 'chat') AS source
                    LIMIT 8
                    """,
                    user_id=user_id,
                )
                for rec in m_res:
                    if rec.get("concept"):
                        misconceptions.append({
                            "concept": str(rec["concept"]),
                            "detail": str(rec.get("detail") or ""),
                            "evidence_quote": str(rec.get("evidence_quote") or ""),
                            "source": str(rec.get("source") or "chat"),
                        })
        except Exception as e:
            print(f"[Neo4j] [!] get_cross_chapter_recall Error: {e}")

        return {"prerequisites": sorted(prereqs), "misconceptions": misconceptions}

    def prune_prerequisite_cycles(self, file_name: str = "") -> int:
        """Remove self-loops and 2-cycles on PREREQUISITE_OF edges to preserve DAG soundness."""
        pruned = 0
        with self._get_snapshot_lock():
            edges = self._edges_store()
            prereq_pairs = {
                (e.get("source"), e.get("target"))
                for e in edges
                if e.get("relation") == "PREREQUISITE_OF"
            }
            cleaned_edges: List[Dict[str, Any]] = []
            for e in edges:
                if e.get("relation") == "PREREQUISITE_OF":
                    src = str(e.get("source") or "")
                    tgt = str(e.get("target") or "")
                    if src == tgt:
                        pruned += 1
                        continue
                    if (tgt, src) in prereq_pairs and src > tgt:
                        pruned += 1
                        continue
                cleaned_edges.append(e)
            self._memory_edges = cleaned_edges
            self._save_local_snapshot()

        if not self._is_available():
            return pruned

        try:
            with self.driver.session() as session:
                res_self = session.run(
                    "MATCH (c:Concept)-[r:PREREQUISITE_OF]->(c) WITH r LIMIT 50 DELETE r RETURN count(r) AS n"
                ).single()
                res_two = session.run(
                    "MATCH (a:Concept)-[r1:PREREQUISITE_OF]->(b:Concept)-[r2:PREREQUISITE_OF]->(a) "
                    "WHERE a.id > b.id WITH r1 LIMIT 50 DELETE r1 RETURN count(r1) AS n"
                ).single()
                db_pruned = int((res_self or {}).get("n", 0) or 0) + int((res_two or {}).get("n", 0) or 0)
                return max(pruned, db_pruned)
        except Exception as e:
            print(f"[Neo4j] [!] prune_prerequisite_cycles Error: {e}")
            return pruned
