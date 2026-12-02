from .config import (
    load_config,
    get_key
)

from .providers.openrouter_provider import OpenRouterProvider
from .providers.gemini_provider import GeminiProvider
from .providers.cloudflare_provider import CloudflareProvider


class ProviderManager:

    def __init__(self):

        cfg = load_config()

        self.providers = []

        if cfg["providers"]["openrouter"]["enabled"]:

            for model in cfg["providers"]["openrouter"]["models"]:

                self.providers.append(
                    OpenRouterProvider(
                        api_key=get_key(
                            "OPENROUTER_API_KEY"
                        ),
                        model=model
                    )
                )

        if cfg["providers"]["gemini"]["enabled"]:

            for model in cfg["providers"]["gemini"]["models"]:

                self.providers.append(
                    GeminiProvider(
                        api_key=get_key(
                            "GEMINI_API_KEY"
                        ),
                        model=model
                    )
                )

        if cfg["providers"]["cloudflare"]["enabled"]:

            for model in cfg["providers"]["cloudflare"]["models"]:

                self.providers.append(
                    CloudflareProvider(
                        account_id=get_key(
                            "CF_ACCOUNT_ID"
                        ),
                        api_token=get_key(
                            "CF_API_TOKEN"
                        ),
                        model=model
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
                    prompt=prompt,
                    schema=schema
                )

            except Exception as e:

                last_error = e

                print(
                    f"Provider failed: {e}"
                )

        raise last_error
