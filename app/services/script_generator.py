import json
import logging

from app.services.azure_openai_client import AzureOpenAIError, azure_chat_json

logger = logging.getLogger("script_generator")

_SYSTEM_PROMPT = """You are an expert YouTube scriptwriter. Given a planned video idea (title, \
description, video_type, thumbnail_prompt, caption, trending topic used), write a full script/outline \
ready for the creator to read from or film against.

For "short" video_type (under 60s): write a tight, timestamped script with a hook in the first 3 \
seconds, 3-5 beats, and a call-to-action ending. Keep total spoken word count realistic for the \
duration (roughly 120-150 words for 60s).

For "long" video_type (8-15 min): write a structured OUTLINE (not a full word-for-word script) with \
timestamped sections: Hook (0:00-0:15), Intro, 3-6 main sections with a one-line description of what \
to say/show in each, and an Outro/CTA. Include suggested on-screen text or B-roll notes where useful.

Respond ONLY with a JSON object of this exact shape:
{
  "format": "full_script|outline",
  "hook": "the exact opening line(s) to say in the first 3-5 seconds",
  "sections": [
    {"timestamp": "0:00-0:15", "title": "Hook", "content": "what to say or show", "notes": "optional b-roll/on-screen text note or null"}
  ],
  "cta": "the exact closing call-to-action line",
  "estimated_word_count": 0
}"""


def _fallback_script(idea: dict) -> dict:
    video_type = idea.get("video_type", "short")
    title = idea.get("title", "your video")
    description = idea.get("description", "")
    is_short = video_type == "short"
    return {
        "format": "full_script" if is_short else "outline",
        "hook": f"Wait — did you know this about {title}?" if is_short else f"Today we're covering {title}.",
        "sections": [
            {"timestamp": "0:00-0:05" if is_short else "0:00-0:20", "title": "Hook", "content": description[:200], "notes": None},
            {"timestamp": "0:05-0:45" if is_short else "0:20-6:00", "title": "Main content", "content": description, "notes": "Fill in specific examples/footage relevant to your niche."},
            {"timestamp": "0:45-0:60" if is_short else "6:00-8:00", "title": "Outro / CTA", "content": "Wrap up and tell viewers what to do next.", "notes": None},
        ],
        "cta": "If this helped, subscribe for more — see you in the next one.",
        "estimated_word_count": 130 if is_short else 900,
    }


async def generate_script(idea: dict) -> dict:
    """idea: dict with title, description, video_type, thumbnail_prompt, caption, trending_topic_used."""
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(idea, ensure_ascii=False)},
    ]
    try:
        content, _, _ = await azure_chat_json(messages, max_completion_tokens=1400)
        data = json.loads(content)
        assert "sections" in data
        return data
    except (AzureOpenAIError, json.JSONDecodeError, AssertionError, KeyError) as exc:
        logger.warning("Falling back to templated script: %s", exc)
        return _fallback_script(idea)


def format_script_as_text(script: dict) -> str:
    """Flattens the structured script into plain text for storage/display."""
    lines = [f"HOOK: {script.get('hook', '')}", ""]
    for s in script.get("sections", []):
        lines.append(f"[{s.get('timestamp', '')}] {s.get('title', '')}")
        lines.append(s.get("content", ""))
        if s.get("notes"):
            lines.append(f"  (Note: {s['notes']})")
        lines.append("")
    lines.append(f"CTA: {script.get('cta', '')}")
    return "\n".join(lines)
