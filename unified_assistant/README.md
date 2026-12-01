# Unified Information Retrieval Assistant (Windows Desktop MVP)

Read-only Windows desktop assistant for keyword-based information retrieval across **Gmail**, **local Excel/CSV files**, and **WhatsApp Business** (conditional on official Meta Coexistence/Cloud API eligibility), with a local **Voice Assistant** wrapper.

## Scope Rules
- **Keyword & structured search only** (SQLite FTS5, SQL filters, Gmail query syntax). No vector database or semantic embeddings.
- **Read-only**: Never sends emails/messages, edits workbooks, or deletes source files.
- **Grounded AI**: Gemini parses queries and summarizes only retrieved evidence with traceable source citations.

## Setup (Phase 1)
```powershell
cd unified_assistant
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
pytest
```
