from abc import ABC, abstractmethod

class BaseProvider(ABC):

    @abstractmethod
    def generate(
        self,
        prompt: str,
        schema=None,
        temperature: float = 0.0
    ):
        pass
