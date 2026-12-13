import os, time
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
_client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)
MODEL = os.getenv("LLM_MODEL")
REVIEW_MODEL = os.getenv("REVIEW_MODEL") or MODEL
MAX_TOKENS_CEILING = 8000


def ask(prompt: str, system: str = "", max_tokens: int = 2048, retries: int = 3, model: str = None) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    content = ""
    for attempt in range(retries):
        try:
            resp = _client.chat.completions.create(
                model=model or MODEL, messages=messages,
                max_tokens=max_tokens, temperature=0.1,
            )
            content = resp.choices[0].message.content or ""
        except Exception as e:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt * 5)   # back off on rate limits
            continue
        if content.strip() or max_tokens >= MAX_TOKENS_CEILING:
            return content
        # Reasoning models (gpt-oss) can spend the whole budget thinking and return no text.
        max_tokens = min(max_tokens * 2, MAX_TOKENS_CEILING)
    return content