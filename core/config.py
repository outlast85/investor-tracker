"""Configuration management for Investor Tracker.

Handles loading/saving YAML config, environment variables (.env),
and provides helpers for API keys, pitch deck reading, and LLM config.
"""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config.yaml"
ENV_PATH = PROJECT_DIR / ".env"
BROWSER_DATA_DIR = Path.home() / ".investor-tracker" / "browser-data"
DB_PATH = PROJECT_DIR / "investor_tracker.db"

DEFAULT_CONFIG = {
    "founder": {
        "name": "",
        "background": "",
        "linkedin_url": "",
        "role": "",
        "expertise": [],
    },
    "startup": {
        "name": "",
        "description": "",
        "industry": "B2B SaaS",
        "funding_stage": "",
        "pitch_summary": "",
        "pitch_deck_path": "",
    },
    "investor_preferences": {
        "geography": "Israel",
        "types": ["angel", "vc", "micro-vc"],
        "stage_focus": ["pre-seed", "seed"],
        "industries": ["B2B SaaS", "enterprise software", "devtools"],
    },
    "scoring_weights": {
        "stage_alignment": 0.20,
        "industry_alignment": 0.20,
        "geography": 0.15,
        "portfolio_similarity": 0.15,
        "past_investments": 0.15,
        "activity_level": 0.15,
    },
    "linkedin": {
        "daily_connection_limit": 20,
        "daily_message_limit": 30,
        "min_delay_seconds": 30,
        "max_delay_seconds": 120,
    },
    "llm": {
        "provider": "openai",
        "model": "",
    },
    "language": "hebrew",
    "knowledgebase_dir": "knowlagebase",
    "discovery": {
        "enabled": True,
        "sources": {
            "snc": {"enabled": True},
            "vc_team_pages": {"enabled": True},
            "crunchbase": {"enabled": True},
            "angellist": {"enabled": True},
            "news_en": {"enabled": True},
            "news_he": {"enabled": True},
            "accelerators": {"enabled": True},
            "events": {"enabled": True},
            "curated_lists": {"enabled": True},
        },
        "linkedin_lookup": {
            "daily_limit": 50,
            "delay_min": 3,
            "delay_max": 8,
        },
        "delays": {
            "between_pages": [2, 5],
            "between_sources": [5, 15],
        },
    },
}


def load_config() -> dict:
    """Load config from YAML file, merging with defaults for missing keys."""
    load_dotenv(ENV_PATH)

    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    else:
        config = {}

    merged = _deep_merge(DEFAULT_CONFIG, config)
    return merged


def save_config(config: dict) -> None:
    """Write config dict to YAML file."""
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(config, f, default_flow_style=False, allow_unicode=True)


def get_openai_key() -> str:
    """Get OpenAI API key from environment. Raises EnvironmentError if not set."""
    key = os.getenv("OPENAI_API_KEY", "")
    if not key:
        raise EnvironmentError(
            "OPENAI_API_KEY not set. Copy .env.example to .env and add your key."
        )
    return key


def get_anthropic_key() -> str:
    """Get Anthropic API key from environment. Raises EnvironmentError if not set."""
    key = os.getenv("ANTHROPIC_API_KEY", "")
    if not key:
        raise EnvironmentError(
            "ANTHROPIC_API_KEY not set. Copy .env.example to .env and add your key."
        )
    return key


def get_serpapi_key() -> str:
    """Get SerpAPI key from environment, or empty string if not set."""
    return os.getenv("SERPAPI_KEY", "")


def get_llm_config(config: dict | None = None) -> dict:
    """Return the LLM configuration block from config.

    Returns dict with 'provider' ('openai'/'anthropic') and 'model' keys.
    """
    if config is None:
        config = load_config()
    return config.get("llm", {"provider": "openai", "model": ""})


def get_pitch_deck_text(config: dict | None = None) -> str:
    """Load pitch deck text from PDF path or pitch_summary fallback.

    If pitch_deck_path is set in config and the PDF exists, extracts text
    using pypdf. Otherwise falls back to startup.pitch_summary.
    """
    if config is None:
        config = load_config()

    startup = config.get("startup", {})
    deck_path = startup.get("pitch_deck_path", "")

    if deck_path:
        path = Path(deck_path)
        if not path.is_absolute():
            path = PROJECT_DIR / path
        if path.exists() and path.suffix.lower() == ".pdf":
            try:
                return _extract_pdf_text(str(path))
            except Exception:
                pass

    return startup.get("pitch_summary", "")


def _extract_pdf_text(pdf_path: str) -> str:
    """Extract text content from a PDF file using pypdf."""
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    pages = []
    for page in reader.pages:
        text = page.extract_text()
        if text:
            pages.append(text.strip())
    return "\n\n".join(pages)


def get_knowledgebase_text(config: dict | None = None) -> str:
    """Load and concatenate all text files from the knowledge base directory.

    Reads all .md and .txt files from the configured knowledgebase_dir
    (default: 'knowlagebase'). Returns concatenated text for use in
    LLM prompts for richer context about the founder and startup.
    """
    if config is None:
        config = load_config()

    kb_dir_name = config.get("knowledgebase_dir", "knowlagebase")
    kb_dir = PROJECT_DIR / kb_dir_name

    if not kb_dir.exists() or not kb_dir.is_dir():
        return ""

    texts = []
    for ext in ("*.md", "*.txt"):
        for filepath in sorted(kb_dir.glob(ext)):
            try:
                content = filepath.read_text(encoding="utf-8").strip()
                if content:
                    texts.append(f"--- {filepath.name} ---\n{content}")
            except Exception:
                continue

    return "\n\n".join(texts)


def is_first_run(config: dict) -> bool:
    """Check if this is the first run (founder/startup names not set)."""
    return not config.get("founder", {}).get("name") or not config.get("startup", {}).get("name")


def _deep_merge(defaults: dict, overrides: dict) -> dict:
    """Recursively merge overrides into defaults, preserving nested structure."""
    result = defaults.copy()
    for key, value in overrides.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result
