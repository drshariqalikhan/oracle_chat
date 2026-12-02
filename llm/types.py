from pydantic import BaseModel

def build_schema_prompt(schema):

    return f"""

Return ONLY valid JSON.

Schema:

{schema.model_json_schema()}
"""
