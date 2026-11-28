
import os
import time
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("OPENROUTER_API_KEY"),
    base_url="https://openrouter.ai/api/v1",
    timeout=120
)

models = {
    "Nemotron 3.5 Lightning":
        "nvidia/nemotron-3.5-lightning:free",
    "Flint":
        "recursive/flint-v1.0:free",
    "Gemma 4 26B":
        "google/gemma-4-26b-a4b-it:free"
}

question = "Who won the 2011 Cricket World Cup? Answer in one sentence."

for name, model_id in models.items():
    print("\n" + "=" * 50)
    print("Testing:", name)

    try:
        response = client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": question}],
            temperature=0,
            max_tokens=500
        )

        choice = response.choices[0]

        print("FINISH REASON:", choice.finish_reason)
        print("CONTENT:", choice.message.content)
        print("REASONING:", getattr(choice.message, "reasoning", None))
        print("USAGE:", response.usage)
        print("COST:", getattr(response.usage, "cost", None))

    except Exception as e:
        print("ERROR:", str(e))

    time.sleep(5)
