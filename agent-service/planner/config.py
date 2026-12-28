"""Settings, read from environment variables."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://planner:planner@localhost:5432/planner")
MODEL = os.environ.get("PLANNER_MODEL", "claude-opus-5-6")
EFFORT = os.environ.get("PLANNER_EFFORT", "medium")


def has_claude() -> bool:
    """Without a key the app runs in demo mode: same figures, but the wording comes from templates."""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))
