"""LLM abstraction layer supporting OpenAI and Anthropic providers.

All LLM calls in the project go through the get_llm() factory, which reads
the provider from config.yaml. This allows switching between OpenAI and
Anthropic without changing calling code.
"""

from abc import ABC, abstractmethod

from core.config import get_anthropic_key, get_llm_config, get_openai_key


class LLMProvider(ABC):
    """Abstract base for LLM providers."""

    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str, max_tokens: int = 500, temperature: float = 0.7) -> str:
        """Generate a text completion given system and user prompts."""
        ...


class OpenAIProvider(LLMProvider):
    """OpenAI GPT provider (gpt-4 by default)."""

    def __init__(self, model: str = ""):
        self.model = model or "gpt-5.2"
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(api_key=get_openai_key())
        return self._client

    def generate(self, system_prompt: str, user_prompt: str, max_tokens: int = 500, temperature: float = 0.7) -> str:
        """Call OpenAI chat completions API."""
        client = self._get_client()
        response = client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            max_completion_tokens=max_tokens,
        )
        return response.choices[0].message.content.strip()


class AnthropicProvider(LLMProvider):
    """Anthropic Claude provider (claude-sonnet-4-5-20250929 by default)."""

    def __init__(self, model: str = ""):
        self.model = model or "claude-sonnet-4-5-20250929"
        self._client = None

    def _get_client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(api_key=get_anthropic_key())
        return self._client

    def generate(self, system_prompt: str, user_prompt: str, max_tokens: int = 500, temperature: float = 0.7) -> str:
        """Call Anthropic messages API."""
        client = self._get_client()
        response = client.messages.create(
            model=self.model,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return response.content[0].text.strip()


def get_llm(config: dict | None = None) -> LLMProvider:
    """Factory: return the configured LLM provider instance.

    Reads 'llm.provider' and 'llm.model' from config. Defaults to OpenAI
    if not specified or if the provider string is unrecognized.
    """
    llm_config = get_llm_config(config)
    provider = llm_config.get("provider", "openai").lower()
    model = llm_config.get("model", "")

    if provider == "anthropic":
        return AnthropicProvider(model=model)
    return OpenAIProvider(model=model)
