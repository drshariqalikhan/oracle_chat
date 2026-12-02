from .config import load_config

from .providers.ollama_provider import OllamaProvider
from .providers.groq_provider import GroqProvider

class ProviderManager:

    def __init__(self):

        cfg = load_config()

        self.providers = []

        if cfg["providers"]["ollama"]["enabled"]:

            self.providers.append(
                OllamaProvider(
                    cfg["providers"]["ollama"]["host"],
                    cfg["providers"]["ollama"]["model"]
                )
            )

        if cfg["providers"]["groq"]["enabled"]:

            self.providers.append(
                GroqProvider(
                    cfg["providers"]["groq"]["api_key"]
                )
            )

    def generate(
        self,
        prompt,
        schema=None
    ):

        last_error = None

        for provider in self.providers:

            try:

                return provider.generate(
                    prompt,
                    schema=schema
                )

            except Exception as e:

                print(
                    f"Provider failed: {e}"
                )

                last_error = e

        raise last_error
