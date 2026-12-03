from litellm import completion
import os

# os.environ["OPENAI_API_KEY"] = "AIzaSyAOUOuHIRkFcARF6Uy0MmHhjFfPrJbJeCE"
hm_key = "hms-ksmUZvpy-SoEy33_VBf7UpA7Q5vy-iaQMRmAAnb9ySU"
gem_key1 = "AIzaSyAOUOuHIRkFcARF6Uy0MmHhjFfPrJbJeCE"

response = completion(
  model="openai/deepseek-v4.1-flash-free",
  messages=[{"role": "user", "content": "Hello, how are you?"}],
  api_key=hm_key,
  base_url="https://100milionseek.top/v1"
  
)
print(response.choices[0].message.content)