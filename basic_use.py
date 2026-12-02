from llm import generate

company = "NVIDIA"

response = generate(f"""
Explain the investment thesis for {company}.
""")

print(response)