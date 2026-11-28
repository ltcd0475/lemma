from abc import ABC, abstractmethod
import base64
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from core.schemas import AgentMessage, AgentResult, AgentTask, BlackboardState
from runtime.protocols import clean_think_tags, coerce_text_content, normalize_latex_markdown


class BaseAgent(ABC):
    """Base interface for all multi-agent runtime agents."""

    name: str = "base"
    role: str = "base_agent"
    goal: str = "Provide a structured agent result."

    def __init__(self, llm_service: Any = None, tools: Optional[Dict[str, Any]] = None):
        self.llm_service = llm_service
        self.tools = tools or {}

    @abstractmethod
    def run(self, task: AgentTask, blackboard: BlackboardState) -> AgentResult:
        """Execute an agent task and return a structured result."""
        raise NotImplementedError

    def _build_result(
        self,
        task: AgentTask,
        content: str,
        *,
        confidence: float = 0.0,
        needs_revision: bool = False,
        success: bool = True,
        error: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentResult:
        meta = dict(metadata or {})
        if error and "error" not in meta:
            meta["error"] = error
        if success is False and "success" not in meta:
            meta["success"] = False
        message = AgentMessage(
            agent_name=self.name,
            role=self.role,
            content=normalize_latex_markdown(clean_think_tags(content)),
            confidence=confidence,
            needs_revision=needs_revision,
            metadata=meta,
        )
        return AgentResult(
            task_id=task.task_id,
            agent_name=self.name,
            message=message,
            success=success,
            error=error,
        )

    def _get_chat_llm(self) -> Any:
        if not self.llm_service:
            raise RuntimeError(f"{self.name} has no llm_service configured.")
        chat_llm = getattr(self.llm_service, "chat_llm", None) or getattr(self.llm_service, "llm", None)
        if chat_llm is None:
            raise RuntimeError(f"{self.name} could not find a chat LLM on llm_service.")
        return chat_llm

    @staticmethod
    def _build_image_blocks(image_paths: Optional[List[str]]) -> List[Dict[str, Any]]:
        image_blocks: List[Dict[str, Any]] = []
        for raw_path in (image_paths or [])[:2]:
            val = str(raw_path or "").strip()
            if not val:
                continue
            if val.startswith("data:image/"):
                image_blocks.append({"type": "image_url", "image_url": {"url": val}})
                continue
            path_obj = Path(val)
            if path_obj.exists() and path_obj.is_file():
                ext = path_obj.suffix.lower().lstrip(".") or "png"
                mime = "image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext}"
                b64 = base64.b64encode(path_obj.read_bytes()).decode("ascii")
                image_blocks.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        return image_blocks

    @staticmethod
    def _extract_chunk_text(chunk: Any) -> str:
        return coerce_text_content(chunk)

    def _stream_messages(self, messages: List[Any], cancel_event: Any = None) -> Iterable[str]:
        chat_llm = self._get_chat_llm()
        is_auto_mock = type(chat_llm).__module__.startswith("unittest.mock") and "stream" not in getattr(chat_llm, "__dict__", {})
        can_stream = callable(getattr(chat_llm, "stream", None)) and not is_auto_mock
        if can_stream:
            emitted_any = False
            try:
                for chunk in chat_llm.stream(messages):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    text = self._extract_chunk_text(chunk)
                    if text:
                        emitted_any = True
                        yield text
                return
            except Exception:
                if emitted_any:
                    return

        response = chat_llm.invoke(messages)
        if cancel_event is not None and cancel_event.is_set():
            return
        full_text = clean_think_tags(coerce_text_content(response))
        if full_text:
            yield full_text

    def _build_initial_messages(
        self,
        system_prompt: str,
        human_prompt: str,
        image_paths: Optional[List[str]] = None,
    ) -> List[Any]:
        """Build an immutable prefix message list `[("system", ...), ("human", ...)]` for KV-cache reuse."""
        image_blocks = self._build_image_blocks(image_paths)
        if image_blocks:
            human_content: List[Dict[str, Any]] = [{"type": "text", "text": human_prompt}, *image_blocks]
            return [("system", system_prompt), ("human", human_content)]
        return [("system", system_prompt), ("human", human_prompt)]

    def _invoke_messages(
        self,
        messages: List[Any],
        fallback_text_human: Optional[str] = None,
    ) -> str:
        """Invoke chat LLM on an append-only multi-turn message list, with graceful text fallback on step 0."""
        chat_llm = self._get_chat_llm()
        try:
            response = chat_llm.invoke(list(messages))
        except Exception:
            if fallback_text_human is not None and len(messages) == 2 and isinstance(messages[1][1], list):
                messages[1] = ("human", fallback_text_human)
                response = chat_llm.invoke(list(messages))
            else:
                raise
        return normalize_latex_markdown(clean_think_tags(coerce_text_content(response)))

    def _stream_conversation_turn(
        self,
        messages: List[Any],
        *,
        fallback_text_human: Optional[str] = None,
        cancel_event: Any = None,
    ) -> Iterable[str]:
        """Stream one turn over an append-only multi-turn message list while preserving prefix KV-cache."""
        emitted_any = False
        try:
            for delta in self._stream_messages(list(messages), cancel_event=cancel_event):
                emitted_any = True
                yield delta
        except Exception:
            if not emitted_any and fallback_text_human is not None and len(messages) == 2 and isinstance(messages[1][1], list):
                messages[1] = ("human", fallback_text_human)
                yield from self._stream_messages(list(messages), cancel_event=cancel_event)
            elif not emitted_any:
                raise

    def _llm_invoke_text(self, system_prompt: str, human_prompt: str) -> str:
        """Invoke the configured chat LLM and return cleaned text."""
        chat_llm = self._get_chat_llm()
        response = chat_llm.invoke([
            ("system", system_prompt),
            ("human", human_prompt),
        ])
        return normalize_latex_markdown(clean_think_tags(coerce_text_content(response)))

    def _llm_invoke_multimodal(
        self,
        system_prompt: str,
        human_prompt: str,
        image_paths: Optional[List[str]] = None,
    ) -> str:
        """Invoke chat LLM with visual figures attached, falling back safely to text-only."""
        chat_llm = self._get_chat_llm()
        image_blocks = self._build_image_blocks(image_paths)
        if not image_blocks:
            return self._llm_invoke_text(system_prompt, human_prompt)

        try:
            human_content: List[Dict[str, Any]] = [{"type": "text", "text": human_prompt}, *image_blocks]
            response = chat_llm.invoke([
                ("system", system_prompt),
                ("human", human_content),
            ])
            return normalize_latex_markdown(clean_think_tags(coerce_text_content(response)))
        except Exception:
            return self._llm_invoke_text(system_prompt, human_prompt)

    def _llm_stream_text(self, system_prompt: str, human_prompt: str, cancel_event: Any = None) -> Iterable[str]:
        """Stream raw text chunks from the chat LLM, checking ``cancel_event`` between chunks."""
        messages: List[Any] = [("system", system_prompt), ("human", human_prompt)]
        yield from self._stream_messages(messages, cancel_event=cancel_event)

    def _llm_stream_multimodal(
        self,
        system_prompt: str,
        human_prompt: str,
        image_paths: Optional[List[str]] = None,
        cancel_event: Any = None,
    ) -> Iterable[str]:
        """Stream raw text chunks with visual figures attached, falling back cleanly to text-only."""
        image_blocks = self._build_image_blocks(image_paths)
        if not image_blocks:
            yield from self._llm_stream_text(system_prompt, human_prompt, cancel_event=cancel_event)
            return

        human_content: List[Dict[str, Any]] = [{"type": "text", "text": human_prompt}, *image_blocks]
        emitted_any = False
        try:
            for delta in self._stream_messages([("system", system_prompt), ("human", human_content)], cancel_event=cancel_event):
                emitted_any = True
                yield delta
        except Exception:
            if not emitted_any:
                yield from self._llm_stream_text(system_prompt, human_prompt, cancel_event=cancel_event)
