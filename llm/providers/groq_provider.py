from openai import OpenAI

from .base import BaseProvider

class GroqProvider(BaseProvider):

    def __init__(self, api_key):

        self.client = OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1"
        )

    def generate(
        self,
        prompt,
        schema=None,
        temperature=0
    ):

        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        )

        return response.choices[0].message.content
