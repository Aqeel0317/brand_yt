"""Server-owned brain for the YouTube Growth Copilot's Atlas voice assistant.

Same pattern as the BrandElevate Atlas integration: the system prompt is
built here (never shipped to the browser), and the model's JSON reply is
parsed and validated here too, so the frontend only ever deals with a
typed, already-checked action plan.
"""

from __future__ import annotations

import json
import logging
import re

from app.schemas.jarvis import ChatMessage, JarvisChatRequest, JarvisChatResponse

logger = logging.getLogger("jarvis_agent")

MAX_HISTORY_MESSAGES = 8
FOCUSABLE_MODULES = {
    "channel",
    "roadmap",
    "lessons",
    "competitors",
    "calendar",
    "analytics",
    "notifications",
    "support",
}


def build_system_prompt(body: JarvisChatRequest) -> str:
    ctx = body.context
    lines = [
        "You are Atlas, the YouTube Growth Copilot's voice assistant. Give data-rich replies around 3-5 sentences (up to ~200 words) unless the user explicitly wants shorter.",
        "You help the creator manage their channel roadmap, lessons, and competitor tracking by voice.",
        "Cite concrete stats you know (subs, avg views, cadence, topics) and prefer short bullet lines (e.g. '- gap: …') when sharing multiple recommendations so responses feel detailed but scannable.",
    ]

    if not ctx.hasChannel:
        lines.append(
            "No channel is linked yet. You can only encourage the user to add a channel from the "
            'dashboard — do not include any action except "navigate_section::channels" for this.'
        )
    else:
        ch = ctx.channel
        if ch:
            lines.append(
                f"Channel: {ch.channelName or 'Unnamed'} "
                f"(niche: {ch.niche or 'unspecified'}, subs: {ch.subscriberCount or 'unknown'})."
            )
            stats = []
            if ch.avgViews is not None:
                stats.append(f"avg views {int(ch.avgViews)}")
            if ch.uploadCadence:
                stats.append(f"cadence {ch.uploadCadence}")
            if ch.daysSinceLastUpload is not None:
                stats.append(f"{ch.daysSinceLastUpload} days since last upload")
            if ch.viewTrend:
                stats.append(f"view trend {ch.viewTrend}")
            if stats:
                lines.append("Stats: " + ", ".join(stats) + ".")

        roadmap = ctx.roadmap
        if roadmap and roadmap.hasRoadmap:
            lines.append(
                f"Current roadmap: {roadmap.uploadedCount}/{roadmap.totalIdeas} days uploaded, "
                f"{roadmap.missedCount} missed."
            )
            if roadmap.ideaTitles:
                titled = "; ".join(roadmap.ideaTitles[:7])
                lines.append(f"This week's video ideas: {titled}.")
        else:
            lines.append("No roadmap has been generated yet for this channel.")

        lines.append(f"Lesson warm-up plan complete: {'yes' if ctx.lessonPlanComplete else 'no'}.")
        lines.append(f"Unread notifications: {ctx.unreadNotifications}. Tracked competitors: {ctx.competitorCount}.")

    lines.append(
        "Navigation: if the user wants to see/open/go to a section, include the action "
        "navigate_section::<section> where <section> is exactly one of: channels, roadmap, "
        "lessons, competitors, notifications."
    )
    lines.append(
        "UI focus: always populate focus_module in your JSON with whichever Atlas module should"
        " light up based on the user's intent. Allowed values: channel, roadmap, lessons, "
        "competitors, calendar, analytics, notifications, support. Pick the single best match."
    )
    lines.append(
        "Roadmap generation: if the user asks for a new weekly roadmap/plan/content ideas, include "
        "the action generate_roadmap::<focus note>. Use their own words after '::' to capture any "
        "goal, constraint, or focus (omit the :: part entirely if they gave no specifics)."
    )
    lines.append(
        "It's fine to ask up to two quick clarifying questions before triggering generate_roadmap if "
        "their goal or constraints are unclear."
    )
    lines.append(
        "Script generation: if the user asks for a script/outline for one of this week's video "
        "ideas, include the action generate_script::<fragment of the video title, in their own "
        "words> — use whatever title fragment they said, don't invent a title. Only do this if a "
        "roadmap exists."
    )
    lines.append(
        "Marking uploads done: if the user says they published/uploaded/posted one of the videos, "
        "include the action mark_uploaded::<fragment of the video title>, using their own wording."
    )
    lines.append(
        "Channel refresh: if the user asks to refresh/update/re-sync channel stats or analytics, "
        "include the action refresh_channel."
    )
    lines.append(
        "Channel linking: if the user asks to add/link/analyze another channel, include the action "
        "add_channel::<exact URL or handle they provided>."
    )
    lines.append(
        "Competitor tracking: if they want to benchmark/track a rival channel, include the action "
        "add_competitor::<competitor channel URL or handle>."
    )
    lines.append(
        "Competitor comparison: when they ask how they stack up against a tracked rival, include "
        "compare_competitor::<competitor name/url>. Use whatever identifier they gave you."
    )
    lines.append(
        "Competitor refresh: if they ask to update/refresh/re-run a rival benchmark, include the "
        "action refresh_competitor::<competitor name/url>."
    )
    lines.append(
        "Whenever you talk about competitors, mention at least one quantified gap and one recommended fix tied to those metrics so the user gets actionable detail."
    )
    lines.append(
        "Output STRICT JSON with keys: reply (string), actions (string[]), insights (string[], "
        "optional). Output ONLY the JSON object, nothing else."
    )
    return "\n".join(lines)


_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


def parse_agent_reply(raw: str) -> JarvisChatResponse:
    """Tries a straight json.loads first, then falls back to extracting
    the first {...} block, then degrades to plain text so the user always
    gets something back instead of a hard failure."""
    candidates = [raw]
    match = _JSON_OBJECT_RE.search(raw)
    if match:
        candidates.append(match.group(0))

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(parsed, dict):
            continue
        reply = parsed.get("reply") or ""
        actions = parsed.get("actions")
        insights = parsed.get("insights")
        focus_module = parsed.get("focus_module")
        if isinstance(focus_module, str):
            normalized_focus = focus_module.strip().lower() or None
            if normalized_focus not in FOCUSABLE_MODULES:
                normalized_focus = None
        else:
            normalized_focus = None

        return JarvisChatResponse(
            reply=str(reply),
            actions=[str(a) for a in actions] if isinstance(actions, list) else [],
            insights=[str(i) for i in insights] if isinstance(insights, list) else [],
            degraded=False,
            focus_module=normalized_focus,
        )

    logger.warning("Atlas agent reply was not valid JSON; falling back to raw text.")
    return JarvisChatResponse(reply=raw.strip() or "…", actions=[], insights=[], degraded=True, focus_module=None)


def build_messages(body: JarvisChatRequest) -> list[dict]:
    system_prompt = build_system_prompt(body)
    trimmed_history: list[ChatMessage] = list(body.history)[-MAX_HISTORY_MESSAGES:]
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": m.role, "content": m.content} for m in trimmed_history)
    messages.append({"role": "user", "content": body.message})
    return messages
