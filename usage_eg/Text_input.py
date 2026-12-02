from llm import generate

with open("article.txt") as f:
    article = f.read()

summary = generate(
    f"""
Summarize this article in 5 bullet points.

{article}
"""
)

print(summary)