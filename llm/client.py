from pydantic import BaseModel

from .manager import ProviderManager
from .types import build_schema_prompt

manager = ProviderManager()

def generate(
    prompt: str,
    schema=None
):

    if schema:

        prompt = (
            build_schema_prompt(schema)
            + "\n\n"
            + prompt
        )

    response = manager.generate(
        prompt,
        schema=schema
    )

    if schema:

        return schema.model_validate_json(
            response
        )

    return response
