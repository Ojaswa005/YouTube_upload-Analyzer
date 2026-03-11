from ..core.config import GROQ_API_KEY, OPENROUTER_API_KEY
from .metadata_service import AIMetadataGenerator
from .thumbnail_generation_service import ThumbnailGenerationService
from .transcript_service import TranscriptService

ai_generator = AIMetadataGenerator(OPENROUTER_API_KEY)
transcript_service = TranscriptService(
    groq_api_key=GROQ_API_KEY,
    openrouter_api_key=OPENROUTER_API_KEY,
)
thumbnail_generator = ThumbnailGenerationService()
