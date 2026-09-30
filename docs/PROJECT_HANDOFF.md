# Green Low Carbon Agent — Project Handoff

This file summarizes the repository contents and the steps needed to continue development on another machine.

## Project scope

Green Low Carbon Agent is a personalized assistant for low carbon living. It combines intent routing, retrieval augmented generation, household energy planning, travel planning, user profiles, multi layer memory, policy and knowledge updates, plugins, and a web interface. The repository README and `AGENTS.md` provide the architecture and module-level details; `CODE_MAPPING.md`, `SPEC.md`, `CHANGELOG.md`, and `docs/` provide additional design and history.

## Main project materials

- `src/`: application, agent, API server, memory, retrieval, profile, energy and travel modules.
- `web/`: browser interface and static assets.
- `knowledge_base/` and `config/`: bundled knowledge and non-secret configuration templates.
- `tests/` and `tests/eval/`: automated checks and retrieval/behavior evaluation data.
- `plugins/`, `skills/`, `.agents/skills/`: plugin and agent skill implementations.
- `开题报告/`, `图片集/`, `green_agent_roadmap_v2.png`: research proposals, source figures, and project roadmap.
- `tests/eval/` and `docs/`: versioned evaluation fixtures and reviewable evaluation/design summaries.
- `Dockerfile`, `docker-compose.yml`, `Makefile`, `agent.bat`, `agent.sh`, and `start_public.bat`: development and launch helpers.

## Set up on a new machine

1. Install Git and Python compatible with `pyproject.toml`.
2. Clone this repository and create a virtual environment.
3. Install core dependencies with `pip install -r requirements.txt`; install optional development or OCR dependencies only when needed using `requirements-dev.txt` or `requirements-ocr.txt`.
4. Copy `.env.example` to `.env` and fill in the API keys and local settings required for the features you plan to use. Never commit `.env`.
5. Start the web service with `cd src; python main.py`, or use the CLI with `python main.py --cli`.
6. Run checks from the repository root with `pytest tests/ -v`.

## Local-only state

Credentials, local TLS private keys, account/profile/conversation databases, vector indexes, logs, caches, virtual environments, and generated test workspaces are intentionally excluded from Git. They are machine-specific or may contain secrets and personal data. The application initializes its databases and indexes locally; configure fresh credentials on each device. The source knowledge base, test fixtures, documentation, and selected evaluation summaries are versioned in the repository.
