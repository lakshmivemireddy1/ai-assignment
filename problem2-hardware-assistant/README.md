# Linux Hardware Q&A Assistant
    pip install -r requirements.txt
    python -m uvicorn app:app
Open http://127.0.0.1:8000

On Linux it reads real hardware. On other systems, or with DEMO=1, it shows labelled sample data.

Safety: fixed command allow-list, shell=False, 5 second timeout, user text never reaches a command.

Limitations: keyword matching instead of an LLM with tool calling; RAM slot details need
passwordless sudo for dmidecode; follow-ups only understand simple words like "it" and "more".
