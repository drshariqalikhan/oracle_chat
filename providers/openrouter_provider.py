import requests

from .base import BaseProvider
from ..exceptions import QuotaExceeded


class OpenRouterProvider(BaseProvider):

    def __init__(
        self,
        api_key: str,
        model: str = "openrouter/free"
    ):

        self.api_key = api_key
        self.model = model

    def generate(
        self,
        prompt: str,
        schema=None,
        temperature: float = 0.0
    ):

        try:

            response = requests.post(
                "https://openrouter.ai/api/v1/responses",
                headers={
                    "Authorization":
                    f"Bearer {self.api_key}",

                    "Content-Type":
                    "application/json"
                },
                json={
                    "model": self.model,
                    "input": prompt
                },
                timeout=180
            )

            response.raise_for_status()

            data = response.json()

            print(
                f"[OpenRouter] Model used: "
                f"{data.get('model')}"
            )

            message = next(
                item
                for item in reversed(data["output"])
                if item["type"] == "message"
            )

            return next(
                part["text"]
                for part in message["content"]
                if part["type"] == "output_text"
            )

        except Exception as e:

            msg = str(e).lower()

            if (
                "429" in msg
                or "quota" in msg
                or "rate limit" in msg
            ):
                raise QuotaExceeded(str(e))

            raise
