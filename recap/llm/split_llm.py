from litellm import completion
import os

# os.environ["OPENAI_API_KEY"] = ""
hm_key = ""
gem_key1 = ""

prompt =f"hello, can you help me?"

response = completion(
  # model="openai/deepseek-v4.1-flash-free",
  model="gemini/gemini-3.5-flash-lite",
  messages=[{"role": "user", "content": prompt}],
  api_key=gem_key1
  # api_key=hm_key,
  # base_url="https://100milionseek.top/v1"
  
)
print(response.choices[0].message.content)