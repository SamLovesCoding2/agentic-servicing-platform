"""Code-rendered replies for compliance categories where wording must not vary."""

from __future__ import annotations

# US-centric (locale is en-US). Contains no completion claims: it does not say a
# transfer or callback has happened.
SAFETY_REPLY = (
    "I'm really sorry you're going through this. If you are in immediate danger, "
    "please call 911. In the US you can also call or text 988 at any time to reach "
    "the Suicide & Crisis Lifeline. I'd like a person from our team to follow up with you."
)


def render_for_categories(categories: tuple[str, ...]) -> str | None:
    """Return a fixed reply when a category demands one, else None."""
    if "safety" in categories:
        return SAFETY_REPLY
    return None
