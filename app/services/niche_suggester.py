import json
import logging

from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json

logger = logging.getLogger("niche_suggester")

_SYSTEM_PROMPT = """You are an expert YouTube channel strategist and career coach. \
A user has just completed an onboarding quiz. Based on their answers, do two things:

1. Summarize their profile into three short lists: strengths, weaknesses, and interests \
(3-6 concise items each, plain everyday language, no fluff).
2. Suggest exactly 3 YouTube channel niches that best fit this person, ranked best first. \
For each niche give: a specific content "angle" (not just the broad niche), why it fits \
their particular strengths/interests/weaknesses, 3 example video ideas they could make in \
their first month, and a difficulty rating (beginner/intermediate/advanced) reflecting how \
hard that niche is to break into.

Favor niches that play to the user's STRENGTHS and genuinely held INTERESTS, and specifically \
avoid suggesting angles that lean on their stated WEAKNESSES (e.g. don't suggest an on-camera \
talking-head format for someone who said they're uncomfortable on camera).

Respond ONLY with a JSON object of this exact shape:
{
  "strengths": ["..."],
  "weaknesses": ["..."],
  "interests": ["..."],
  "suggested_niches": [
    {
      "niche": "string",
      "angle": "string",
      "why_it_fits": "string",
      "example_video_ideas": ["string", "string", "string"],
      "difficulty": "beginner|intermediate|advanced"
    }
  ]
}"""


def _fallback_result(answers: dict) -> dict:
    """Rule-based fallback used if Azure OpenAI isn't configured or the
    call fails, so onboarding never hard-blocks the user."""
    interests = answers.get("interests") or answers.get("topics") or []
    if isinstance(interests, str):
        interests = [interests]
    interests = interests or ["general content"]

    niche = interests[0] if interests else "lifestyle"
    return {
        "strengths": ["Consistency potential", "Clear interests to build on"],
        "weaknesses": ["Profile not fully analyzed — AI suggestions unavailable right now"],
        "interests": interests,
        "suggested_niches": [
            {
                "niche": niche,
                "angle": f"Beginner-friendly {niche} tips and walkthroughs",
                "why_it_fits": "Based directly on the interest you listed in onboarding.",
                "example_video_ideas": [
                    f"Top 5 {niche} mistakes beginners make",
                    f"{niche} explained in 60 seconds",
                    f"My {niche} setup / routine",
                ],
                "difficulty": "beginner",
            }
        ],
    }


async def generate_niche_suggestions(answers: dict) -> dict:
    """Calls GPT-4.1-mini to analyze onboarding answers and suggest niches.
    Falls back to a simple rule-based result if AI is unavailable."""
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": f"Onboarding answers (JSON):\n{json.dumps(answers, ensure_ascii=False)}"},
    ]
    try:
        content, _, _ = await azure_chat_json(messages, max_completion_tokens=2000)
        data = json.loads(content)
        # Minimal shape validation
        assert "suggested_niches" in data
        return data
    except AzureOpenAIError as e:
        logger.warning("Falling back to rule-based niche suggestions: %s", e)
        return _fallback_result(answers)
    except (json.JSONDecodeError, AssertionError, KeyError) as e:
        logger.warning("AI returned unexpected niche-suggestion shape, falling back: %s", e)
        return _fallback_result(answers)
