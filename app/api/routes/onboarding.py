from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import OnboardingProfile, User
from app.schemas.onboarding import (
    NextQuestionResponse, OnboardingResult, OnboardingSubmitRequest, Question, QuestionOption,
    QuestionsResponse,
)
from app.services.niche_suggester import generate_niche_suggestions

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


# Decision-tree quiz definition. Unlike a flat questionnaire, each answer
# determines exactly which question comes next (`next_map` / `next_default`),
# so two people never see the same conversation unless they actually gave
# the same answers. The frontend just follows the graph — it does no
# next-question guessing of its own. A question with no resolvable "next"
# ends the chat and triggers submission.
_QUESTIONS: list[Question] = [
    Question(
        key="experience_level",
        question="Where are you in your YouTube journey right now?",
        helper="This lets the chatbot know whether to focus on launch prep or acceleration.",
        type="single",
        audience=["core"],
        priority=100,
        options=[
            QuestionOption(value="brand_new", label="Brand new — no channel yet"),
            QuestionOption(value="have_channel_small", label="I have a channel, under 1,000 subs"),
            QuestionOption(value="have_channel_growing", label="I have a channel, 1,000+ subs and growing"),
        ],
        next_map={
            "brand_new": "camera_setup_confidence",
            "have_channel_small": "growth_bottleneck",
            "have_channel_growing": "growth_bottleneck",
            # If a user supplies a custom free-text answer, fall back to the
        },
        # If a user supplies a custom free-text answer, follow the general
        # growth path instead of ending the chat prematurely.
        next_default="growth_bottleneck",
    ),
    Question(
        key="camera_setup_confidence",
        question="Describe your current camera + mic situation.",
        helper="Even a sentence lets us recommend the right gear tutorials.",
        type="text",
        audience=["new_creator"],
        priority=45,
        next_default="goal",
    ),
    Question(
        key="goal",
        question="What would make YouTube feel like a win for you this year?",
        helper="We align content ideas, monetization paths, or community plays based on this.",
        type="single",
        audience=["core"],
        priority=90,
        options=[
            QuestionOption(value="monetization", label="Consistent income / monetization"),
            QuestionOption(value="brand_awareness", label="Grow my brand or business"),
            QuestionOption(value="creative_outlet", label="Creative outlet / fun"),
            QuestionOption(value="community", label="Build a community"),
        ],
        next_default="interests",
    ),
    Question(
        key="growth_bottleneck",
        question="What metric stresses you out the most right now?",
        helper="Helps us tune the roadmap for retention, CTR, or monetization.",
        type="single",
        audience=["growing_creator"],
        priority=50,
        options=[
            QuestionOption(value="views", label="Views / impressions"),
            QuestionOption(value="retention", label="Audience retention"),
            QuestionOption(value="ctr", label="Click-through rate"),
            QuestionOption(value="subs", label="Subscriber growth"),
            QuestionOption(value="revenue", label="Revenue / monetization"),
        ],
        next_default="goal",
    ),
    Question(
        key="interests",
        question="Which topics genuinely light you up? (pick all that apply)",
        helper="We bias niche suggestions toward what you actually enjoy talking about.",
        type="multi",
        audience=["core"],
        priority=80,
        options=[
            QuestionOption(value="tech", label="Tech & gadgets"),
            QuestionOption(value="gaming", label="Gaming"),
            QuestionOption(value="finance", label="Finance & money"),
            QuestionOption(value="fitness", label="Fitness & health"),
            QuestionOption(value="cooking", label="Cooking & food"),
            QuestionOption(value="beauty", label="Beauty & fashion"),
            QuestionOption(value="education", label="Education & tutorials"),
            QuestionOption(value="comedy", label="Comedy & entertainment"),
            QuestionOption(value="travel", label="Travel"),
            QuestionOption(value="business", label="Business & entrepreneurship"),
        ],
        next_default="content_struggles",
    ),
    Question(
        key="content_struggles",
        question="What feels like the biggest drag in your process right now?",
        helper="We'll spin up resources or lesson plans around the top pain points.",
        type="multi",
        audience=["core"],
        priority=75,
        options=[
            QuestionOption(value="writing", label="Writing / scripting"),
            QuestionOption(value="editing", label="Editing"),
            QuestionOption(value="speaking", label="Speaking confidently"),
            QuestionOption(value="design", label="Thumbnails / design"),
            QuestionOption(value="consistency", label="Showing up consistently"),
            QuestionOption(value="ideas", label="Fresh idea flow"),
            QuestionOption(value="tech_setup", label="Camera/mic setup"),
        ],
        next_default="on_camera_comfort",
    ),
    Question(
        key="on_camera_comfort",
        question="How do you feel about being on camera?",
        helper="Camera-shy creators get extra delivery training recommendations.",
        type="single",
        audience=["core"],
        priority=70,
        options=[
            QuestionOption(value="very_comfortable", label="Love it — it's my zone"),
            QuestionOption(value="somewhat", label="I'm warming up to it"),
            QuestionOption(value="prefer_faceless", label="Prefer faceless / voiceover"),
        ],
        next_map={
            "somewhat": "speaking_edge",
        },
        next_default="content_skills",
    ),
    Question(
        key="speaking_edge",
        question="What makes speaking on camera feel awkward right now?",
        helper="We can queue rehearsals or improv drills specifically for that.",
        type="text",
        audience=["new_creator"],
        priority=40,
        next_default="content_skills",
    ),
    Question(
        key="content_skills",
        question="Which skills already feel like your superpower? (pick all)",
        helper="Knowing your strengths lets the AI double-down on them.",
        type="multi",
        audience=["core"],
        priority=65,
        options=[
            QuestionOption(value="writing", label="Writing / scripting"),
            QuestionOption(value="editing", label="Editing"),
            QuestionOption(value="speaking", label="Speaking / presenting"),
            QuestionOption(value="design", label="Design / thumbnails"),
            QuestionOption(value="research", label="Research & facts"),
            QuestionOption(value="storytelling", label="Storytelling"),
            QuestionOption(value="humor", label="Humor"),
            QuestionOption(value="technical", label="Deep subject expertise"),
        ],
        next_default="time_availability",
    ),
    Question(
        key="time_availability",
        question="Real talk — how many hours per week can you invest?",
        helper="We size the roadmap and lesson plan to the actual time you have.",
        type="single",
        audience=["core"],
        priority=60,
        options=[
            QuestionOption(value="lt_2h", label="Under 2 hours"),
            QuestionOption(value="2_5h", label="2–5 hours"),
            QuestionOption(value="5_10h", label="5–10 hours"),
            QuestionOption(value="10h_plus", label="10+ hours"),
        ],
        next_default="video_length_preference",
    ),
    Question(
        key="video_length_preference",
        question="Do you naturally lean short-form, long-form, or a mix?",
        helper="Helps the bot bias for Shorts vs deep dives.",
        type="single",
        audience=["core"],
        priority=55,
        options=[
            QuestionOption(value="shorts", label="Short-form"),
            QuestionOption(value="long", label="Long-form"),
            QuestionOption(value="mix", label="Mix of both"),
        ],
        next_default="audience_avatar",
    ),
    Question(
        key="audience_avatar",
        question="Who are you hoping hits subscribe? Paint the person in a sentence.",
        helper="The clearer the avatar, the sharper your roadmap messaging.",
        type="text",
        audience=["core"],
        priority=35,
        # No next_default -> this is a leaf node; answering it submits the quiz.
    ),
]

_QUESTIONS_BY_KEY: dict[str, Question] = {q.key: q for q in _QUESTIONS}
_ROOT_KEY = "experience_level"


def _resolve_next_key(question: Question, answer) -> str | None:
    """Pure branching logic: given the question that was just answered and
    the answer given, return the key of the next question (or None to end
    the chat). Single-select questions can route differently per option;
    everything else falls back to next_default."""
    if question.type == "single" and isinstance(answer, str) and answer in question.next_map:
        return question.next_map[answer]
    return question.next_default


@router.get("/questions", response_model=QuestionsResponse)
def get_questions():
    return QuestionsResponse(questions=_QUESTIONS)


@router.get("/next", response_model=NextQuestionResponse)
def get_next_question(after: str | None = None, answer: str | None = None):
    """Resolve the next question in the decision tree.

    - `after` omitted -> returns the root question.
    - `after=<key>&answer=<value>` -> returns whatever that question's
      branch says comes next (or `question: null` if the tree ends here).
    """
    if after is None:
        return NextQuestionResponse(question=_QUESTIONS_BY_KEY.get(_ROOT_KEY))

    current = _QUESTIONS_BY_KEY.get(after)
    if current is None:
        return NextQuestionResponse(question=_QUESTIONS_BY_KEY.get(_ROOT_KEY))

    next_key = _resolve_next_key(current, answer)
    if next_key is None:
        return NextQuestionResponse(question=None)
    return NextQuestionResponse(question=_QUESTIONS_BY_KEY.get(next_key))


@router.post("/submit", response_model=OnboardingResult)
async def submit_onboarding(
    body: OnboardingSubmitRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = await generate_niche_suggestions(body.answers)

    profile = user.onboarding
    if profile is None:
        profile = OnboardingProfile(user_id=user.id)
        db.add(profile)

    profile.answers = body.answers
    profile.strengths = result.get("strengths", [])
    profile.weaknesses = result.get("weaknesses", [])
    profile.interests = result.get("interests", [])
    profile.suggested_niches = result.get("suggested_niches", [])

    db.commit()
    db.refresh(profile)

    return OnboardingResult(
        strengths=profile.strengths,
        weaknesses=profile.weaknesses,
        interests=profile.interests,
        suggested_niches=profile.suggested_niches,
    )


@router.get("/result", response_model=OnboardingResult)
def get_onboarding_result(user: User = Depends(get_current_user)):
    profile = user.onboarding
    if profile is None:
        return OnboardingResult(strengths=[], weaknesses=[], interests=[], suggested_niches=[])
    return OnboardingResult(
        strengths=profile.strengths,
        weaknesses=profile.weaknesses,
        interests=profile.interests,
        suggested_niches=profile.suggested_niches,
    )
