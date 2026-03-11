# YouTube Helper Bot (FastAPI)

Feature-oriented YouTube helper app.

Current feature:
- `youtube_uploader`: video upload + transcript/notes + AI metadata + YouTube publish flow
  - includes AI thumbnail generation (Pollinations primary, Hugging Face FLUX fallback)
- `comment_analysis`: comment sync + sentiment/intent/theme analysis + audience insights export
  - supports LLM-based analysis via selectable Groq model in UI

## Architecture

```txt
app.py                         # top-level entrypoint
youtube_helper/                # parent app shell
  main.py                      # helper app factory + feature mounts
  api/
    router.py                  # parent routes
    routes/
      home.py                  # feature hub routes
  features/
    registry.py                # active feature registry
    uploader.py                # uploader feature registration
    comment_analysis.py        # comment analysis feature registration
yt_uploader/                   # uploader feature implementation
  main.py                      # uploader app factory
  api/
    router.py
    routes/
      web.py
  core/
  models/
  repositories/
  services/
  workers/
  utils/
templates/index.html           # uploader feature UI
yt_comment_analysis/           # comment-analysis feature implementation
  main.py
  api/
  core/
  models/
  repositories/
  services/
  workers/
templates/comment_analysis.html # comment-analysis feature UI
```

## Routes

- Helper hub: `http://127.0.0.1:8000/`
- Uploader feature: `http://127.0.0.1:8000/features/uploader/`
- Shortcut to uploader: `http://127.0.0.1:8000/uploader`
- Comment analysis feature: `http://127.0.0.1:8000/features/comment-analysis/`
- Shortcut to comment analysis: `http://127.0.0.1:8000/comment-analysis`

## Planning Docs

- `docs/comment_analysis_full_spec.md` - full product and execution plan for the upcoming comment-analysis feature.

## Requirements

```txt
fastapi>=0.115.0
uvicorn[standard]>=0.30.0
jinja2>=3.1.0
python-multipart>=0.0.9
moviepy>=1.0.3
google-auth>=2.17.0
google-auth-oauthlib>=1.0.0
google-auth-httplib2>=0.2.0
google-api-python-client>=2.85.0
requests>=2.28.0
```

## Setup

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Configure env values in `.env` (or `.env.example`):

```env
OPENROUTER_API_KEY=your_openrouter_api_key
GROQ_API_KEY=your_groq_api_key
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_WHISPER_MODEL=whisper-large-v3-turbo
HF_TOKEN=your_huggingface_token_optional
THUMBNAIL_HF_MODEL_URL=https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell
CLIENT_SECRETS_FILE=client_secrets.json
OPENROUTER_METADATA_MODELS=meta-llama/llama-3.3-70b-instruct:free,meta-llama/llama-3.2-3b-instruct:free,mistralai/mistral-small-3.1-24b-instruct:free,openai/gpt-oss-20b:free,nvidia/nemotron-3-nano-30b-a3b:free,google/gemma-3n-e4b-it:free,qwen/qwen3-next-80b-a3b-instruct:free,stepfun/step-3.5-flash:free,arcee-ai/trinity-mini:free,deepseek/deepseek-r1-0528:free
```

4. Place your Google OAuth client JSON in project root:
- Preferred: `client_secrets.json`
- Also supported: `client_secrets_json.example`

## Run

```bash
uvicorn app:app --reload
```

Alternative:

```bash
python app.py
```

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -t .
```

## Notes

- Uploader routes are mount-aware and work under `/features/uploader`.
- Browser voice recognition depends on browser support (`SpeechRecognition` / `webkitSpeechRecognition`).
- YouTube OAuth stores credentials in `youtube_credentials.pickle`.
- Logs are written to `app_logs.txt` and `app_log.txt`.
