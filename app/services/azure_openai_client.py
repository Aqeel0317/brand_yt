import logging

from openai import APIStatusError, AsyncOpenAI, RateLimitError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("azure_openai")


class AzureOpenAIError(Exception):
    """Raised after retries are exhausted or on a non-retryable error —
    routes catch this and return a clean error to the client instead of
    letting an unhandled provider exception bubble up as a 500."""


def _client() -> AsyncOpenAI:
    """AsyncOpenAI client compatible with Azure AI Foundry endpoints
    (*.services.ai.azure.com, standard OpenAI v1 pathing /openai/v1)."""
    if not (settings.AZURE_OPENAI_ENDPOINT and settings.AZURE_OPENAI_API_KEY):
        raise AzureOpenAIError("Azure OpenAI is not configured on the server.")

    base_endpoint = settings.AZURE_OPENAI_ENDPOINT.rstrip("/")
    if not base_endpoint.endswith("/openai/v1"):
        base_endpoint = f"{base_endpoint.split('/openai')[0]}/openai/v1"

    return AsyncOpenAI(
        base_url=base_endpoint,
        api_key=settings.AZURE_OPENAI_API_KEY,
        max_retries=3,
    )


def _log_retry(retry_state):
    logger.warning(
        "Azure OpenAI call throttled/retrying (attempt %s): %s",
        retry_state.attempt_number,
        retry_state.outcome.exception(),
    )


_retry_policy = dict(
    retry=retry_if_exception_type(RateLimitError),
    wait=wait_exponential(multiplier=1, min=1, max=20),
    stop=stop_after_attempt(3),
    before_sleep=_log_retry,
    reraise=True,
)


@retry(**_retry_policy)
async def _chat_call(client: AsyncOpenAI, **kwargs):
    return await client.chat.completions.create(**kwargs)


async def azure_chat_json(
    messages: list[dict],
    temperature: float = 1.0,
    max_completion_tokens: int = 3000,
) -> tuple[str, int | None, int | None]:
    """Text generation via the GPT-4.1-mini Azure deployment, forced to
    return a JSON object. Returns (content, prompt_tokens, completion_tokens)."""
    client = _client()

    kwargs = {
        "model": settings.AZURE_OPENAI_DEPLOYMENT,
        "messages": messages,
        "max_completion_tokens": max_completion_tokens,
        "response_format": {"type": "json_object"},
    }
    if temperature == 1.0:
        kwargs["temperature"] = 1.0
    else:
        kwargs["temperature"] = temperature

    try:
        resp = await _chat_call(client, **kwargs)
    except RateLimitError as e:
        raise AzureOpenAIError(
            "The AI service is busy right now (rate limited after 3 retries). Please try again shortly."
        ) from e
    except APIStatusError as e:
        raise AzureOpenAIError(f"Azure OpenAI error ({e.status_code}): {e.message}") from e
    except Exception as e:  # noqa: BLE001
        raise AzureOpenAIError(f"Azure OpenAI request failed: {e}") from e

    content = resp.choices[0].message.content or ""
    usage = resp.usage
    return (
        content,
        (usage.prompt_tokens if usage else None),
        (usage.completion_tokens if usage else None),
    )
