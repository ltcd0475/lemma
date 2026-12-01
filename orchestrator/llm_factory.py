from typing import Any

from config.settings import settings
from orchestrator.rate_limiter import (
    RateLimitedLLMProxy,
    SlidingWindowRateLimiter,
    get_global_rate_limiter,
    resolve_effective_max_rpm,
)


class LLMFactory:
    """Factory to instantiate the appropriate ChatModel based on configuration."""

    @staticmethod
    def create_llm(provider: str, model_name: str, base_url: str, temperature: float, max_tokens: int = 2048, top_p: float = 0.2, **kwargs) -> Any:
        # Capture internal keys before cleaning up kwargs
        openai_key = kwargs.get("openai_api_key", "not-needed")
        groq_key = kwargs.get("groq_api_key")
        google_key = kwargs.get("google_api_key")
        anthropic_key = kwargs.get("anthropic_api_key")
        deepseek_key = kwargs.get("deepseek_api_key")
        explicit_limiter = kwargs.pop("rate_limiter", None)
        llm_max_rpm = kwargs.pop("llm_max_rpm", None)
        llm_max_retries = kwargs.pop("llm_max_retries", None)
        provider_norm = provider.lower()
        if provider_norm == "anthropic":
            provider_norm = "claude"

        if provider_norm == "groq" and not groq_key:
            raise ValueError("⚠️ GROQ_API_KEY is missing! Please configure it in your environment or .env file.")
        elif provider_norm == "openai" and not openai_key:
            raise ValueError("⚠️ OPENAI_API_KEY is missing! Please configure it in your environment or .env file.")
        elif provider_norm == "gemini" and not google_key:
            raise ValueError("⚠️ GOOGLE_API_KEY is missing! Please configure it in your environment or .env file.")
        elif provider_norm == "claude" and not anthropic_key:
            raise ValueError("⚠️ ANTHROPIC_API_KEY is missing! Please configure it in your environment or .env file.")
        elif provider_norm == "deepseek" and not deepseek_key:
            raise ValueError("⚠️ DEEPSEEK_API_KEY is missing! Please configure it in your environment or .env file.")

        # Clean up kwargs to avoid passing internal config keys to LangChain models
        for key in ("openai_api_key", "google_api_key", "groq_api_key", "anthropic_api_key", "deepseek_api_key"):
            kwargs.pop(key, None)

        configured_provider = str(getattr(settings, "llm_provider", "ollama") or "ollama").lower()
        configured_rpm = getattr(settings, "llm_max_rpm", None)
        if explicit_limiter is not None:
            limiter = explicit_limiter
        elif llm_max_rpm is None and provider_norm == configured_provider:
            limiter = get_global_rate_limiter()
        elif llm_max_rpm == configured_rpm and provider_norm == configured_provider:
            limiter = get_global_rate_limiter()
        else:
            limiter = SlidingWindowRateLimiter(
                max_rpm=resolve_effective_max_rpm(provider_norm, llm_max_rpm)
            )

        if provider_norm == "ollama":
            from langchain_openai import ChatOpenAI

            kwargs.setdefault("max_retries", 0)
            model = ChatOpenAI(
                base_url=base_url,
                api_key="not-needed",
                model=model_name,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                **kwargs,
            )
        elif provider_norm == "groq":
            from langchain_groq import ChatGroq

            kwargs.setdefault("max_retries", 0)
            model = ChatGroq(
                groq_api_key=groq_key,
                model_name=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
        elif provider_norm == "openai":
            from langchain_openai import ChatOpenAI

            kwargs.setdefault("max_retries", 0)
            model = ChatOpenAI(
                base_url=base_url if base_url else None,
                api_key=openai_key,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
        elif provider_norm == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            model_kwargs = kwargs.pop("model_kwargs", None)
            if isinstance(model_kwargs, dict):
                resp_fmt = model_kwargs.get("response_format")
                if isinstance(resp_fmt, dict) and resp_fmt.get("type") == "json_object":
                    kwargs.setdefault("response_mime_type", "application/json")

            # attempts=1 disables hidden google.genai HTTP retries so RateLimitedLLMProxy owns retries & pacing
            kwargs.setdefault("max_retries", 1)
            model = ChatGoogleGenerativeAI(
                google_api_key=google_key,
                model=model_name,
                temperature=temperature,
                max_output_tokens=max_tokens,
                **kwargs,
            )
        elif provider_norm == "claude":
            from langchain_anthropic import ChatAnthropic

            kwargs.pop("model_kwargs", None)
            kwargs.setdefault("max_retries", 0)
            model = ChatAnthropic(
                anthropic_api_key=anthropic_key,
                model_name=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
        elif provider_norm == "deepseek":
            from langchain_openai import ChatOpenAI

            if "reasoner" in model_name.lower():
                kwargs.pop("model_kwargs", None)
            kwargs.setdefault("max_retries", 0)
            model = ChatOpenAI(
                base_url=base_url if (base_url and "11434" not in base_url) else "https://api.deepseek.com/v1",
                api_key=deepseek_key,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
        else:
            raise ValueError(f"Unsupported LLM provider: {provider}")

        return RateLimitedLLMProxy(
            model,
            limiter=limiter,
            max_retries=llm_max_retries,
            op_prefix=f"{provider_norm}:{model_name}",
        )
