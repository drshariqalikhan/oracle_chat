import requests

from .base import BaseProvider

class OllamaProvider(BaseProvider):

    def __init__(self, host, model):

        self.host = host
        self.model = model

    def generate(
        self,
        prompt,
        schema=None,
        temperature=0
    ):

        response = requests.post(
            f"{self.host}/api/generate",
            json={
                "model": self.model,
                "prompt": prompt,
                "stream": False
            },
            timeout=120
        )

        response.raise_for_status()

        return response.json()["response"]
