from pydantic import BaseModel
from llm import generate



class StockAnalysis(BaseModel):

    sentiment: str
    bullish_points: list[str]
    bearish_points: list[str]


result = generate(
    """
    Analyze MRVL stock.
    """,
    schema=StockAnalysis
)

print(f"feeling is : {result.sentiment}")
print(f"Bulls say : {result.bullish_points}") 
print(f"Bears say {result.bearish_points}")   