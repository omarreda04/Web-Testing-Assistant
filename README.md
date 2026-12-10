# Human-in-the-Loop Web Testing Assistant

## Setup (Windows, Python 3.13)

1. `python -m venv venv`
2. Activate it: `.\venv\Scripts\Activate.ps1` (PowerShell) or `source venv/Scripts/activate` (Git Bash)
3. `pip install -r requirements.txt`
4. `python -m playwright install chromium` (only needed if you do not use the installed Chrome)
5. Copy `.env.example` to `.env` and put your free Gemini API key in it
   (get one at https://aistudio.google.com/apikey). The model is set by `GEMINI_MODEL`.

## Run

| What | Command (from the repo root) |
|---|---|
| The assistant | `python -m uvicorn backend.main:app --reload --reload-dir backend` then open http://127.0.0.1:8000 |
| Practice site, original | `python practice_site/serve.py v1` (http://127.0.0.1:8001) |
| Practice site, modified | stop v1, then `python practice_site/serve.py v2` |
| Tests | `python -m pytest -q` |
| Start from an empty assistant | `python reset_storage.py` (asks first; `--backup` keeps a copy instead of deleting) |

`--reload-dir backend` matters: test runs write `.py` files under `storage/runs/`, and a plain `--reload`
would restart the server in the middle of a run.

## Model and resources

- Provider: Google Gemini API, free tier, through its OpenAI-compatible endpoint. No paid API is used.
- Model: `gemini-3.5-flash-lite`, temperature 0.2, `reasoning_effort` low (`GEMINI_REASONING_EFFORT`).
  Measured on the code-generation prompt (788 in / 393 out tokens): 43.0 s with the provider default,
  4.3 s with low, same checked result. Gemini rejects `none` for this model. Token counts come from the provider; if it sends none,
  they are estimated (4 characters per token) and labeled as estimates.
- Only public or local practice sites should be inspected: selected page data is sent to the model provider.
