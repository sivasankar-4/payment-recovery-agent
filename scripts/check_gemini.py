import os

from dotenv import load_dotenv
from google import genai

load_dotenv()

model = os.getenv("GEMINI_MODEL") or "gemini-3.6-flash"
client = genai.Client()
response = client.models.generate_content(
    model=model, contents="Reply with exactly: Gemini connection works"
)
print(f"[{model}]", response.text)
