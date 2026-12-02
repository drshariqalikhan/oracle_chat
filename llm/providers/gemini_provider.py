from google import genai

from .base import BaseProvider
from ..exceptions import QuotaExceeded


class GeminiProvider(BaseProvider):

    def __init__(
        self,
        api_key: str,
        model: str
    ):

        self.model = model

        self.client = genai.Client(
            api_key=api_key
        )

    def generate(
        self,
        prompt: str,
        schema=None,
        temperature: float = 0.0
    ):

        try:

            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt
            )

            return response.text

        except Exception as e:

            msg = str(e).lower()

            if (
                '429' in msg
                or 'quota' in msg
                or 'resource exhausted' in msg
                or 'rate limit' in msg
            ):
                raise QuotaExceeded(str(e))

            raise
