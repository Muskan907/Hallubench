
import os
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("OPENROUTER_API_KEY")

if not api_key:
    raise ValueError("OPENROUTER_API_KEY not found in .env")

client = OpenAI(
    api_key=api_key,
    base_url="https://openrouter.ai/api/v1"
)

print("Testing Nemotron through OpenRouter...")

response = client.chat.completions.create(
    model="nvidia/nemotron-3-ultra-550b-a55b:free",
    messages=[
        {
            "role": "user",
            "content": "Who won the 2011 Cricket World Cup?"
        }
    ],
    temperature=0,
    max_tokens=300
)

print("\nNEMOTRON RESPONSE:")
print(response.choices[0].message.content)

print("\nUsage:")
print(response.usage)
