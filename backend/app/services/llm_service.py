from groq import AsyncGroq
from backend.app.config.settings import settings

class GroqLLMService:
    def __init__(self):
        self.model_name = settings.llm_model
        self.groq_client = AsyncGroq(api_key=settings.groq_api_key, max_retries=0)
