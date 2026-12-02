from openai import OpenAI

from .base import BaseProvider
from ..exceptions import QuotaExceeded


class OpenRouterProvider(BaseProvider):

    def __init__(
        self,
        api_key: str,
        model: str
    ):

        self.model = model

        self.client = OpenAI(
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1"
        )

    def generate(
        self,
        prompt: str,
        schema=None,
        temperature: float = 0.0
    ):

        try:

            response = self.client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=[
                    {
                        "role": "user",
                        "content": prompt
                    }
                ]
            )

            return (
                response
                .choices[0]
                .message
                .content
            )

        except Exception as e:

            msg = str(e).lower()

            if (
                '429' in msg
                or 'quota' in msg
                or 'rate limit' in msg
            ):
                raise QuotaExceeded(str(e))

            raise
