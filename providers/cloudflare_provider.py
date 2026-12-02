import requests

from .base import BaseProvider
from ..exceptions import QuotaExceeded


class CloudflareProvider(BaseProvider):

    def __init__(
        self,
        account_id: str,
        api_token: str,
        model: str
    ):

        self.account_id = account_id
        self.api_token = api_token
        self.model = model

    def generate(
        self,
        prompt: str,
        schema=None,
        temperature: float = 0.0
    ):

        url = (
            f"https://api.cloudflare.com/client/v4/"
            f"accounts/{self.account_id}/"
            f"ai/run/{self.model}"
        )

        headers = {
            "Authorization":
            f"Bearer {self.api_token}",

            "Content-Type":
            "application/json"
        }

        payload = {
            "messages": [
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        }

        try:

            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=180
            )

            if response.status_code == 429:
                raise QuotaExceeded(
                    "Cloudflare quota exceeded"
                )

            response.raise_for_status()

            data = response.json()

            if (
                "result" in data
                and "response" in data["result"]
            ):
                return data["result"]["response"]

            raise Exception(
                f"Unexpected response: {data}"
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
