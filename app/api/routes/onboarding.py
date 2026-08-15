from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.database import get_db
from app.db.models import OnboardingProfile, User
from app.schemas.onboarding import (
    OnboardingResult, OnboardingSubmitRequest, Question, QuestionOption, QuestionsResponse,
)
from app.services.niche_suggester import generate_niche_suggestions

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


# Static quiz definition. The frontend renders these in order; answers come
# back as {question_key: answer} in OnboardingSubmitRequest.
_QUESTIONS: list[Question] = [
    Question(
        key="interests",
        question="Which topics genuinely interest you? (pick all that apply)",
        type="multi",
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
    ),
    Question(
        key="on_camera_comfort",
        question="How comfortable are you appearing on camera?",
        type="single",
        options=[
            QuestionOption(value="very_comfortable", label="Very comfortable — I love being on camera"),
            QuestionOption(value="somewhat", label="Somewhat comfortable"),
            QuestionOption(value="prefer_faceless", label="I'd rather stay off-camera (voiceover/screen recording)"),
        ],
    ),
    Question(
        key="content_skills",
        question="Which of these do you already feel strong at? (pick all that apply)",
        type="multi",
        options=[
            QuestionOption(value="writing", label="Writing / scripting"),
            QuestionOption(value="editing", label="Video editing"),
            QuestionOption(value="speaking", label="Public speaking / presenting"),
            QuestionOption(value="design", label="Graphic design / thumbnails"),
            QuestionOption(value="research", label="Research & fact-finding"),
            QuestionOption(value="storytelling", label="Storytelling"),
            QuestionOption(value="humor", label="Comedy / humor"),
            QuestionOption(value="technical", label="Technical / subject-matter expertise"),
        ],
    ),
    Question(
        key="content_struggles",
        question="Which of these feel hardest for you right now? (pick all that apply)",
        type="multi",
        options=[
            QuestionOption(value="writing", label="Writing / scripting"),
            QuestionOption(value="editing", label="Video editing"),
            QuestionOption(value="speaking", label="Public speaking / presenting"),
            QuestionOption(value="design", label="Graphic design / thumbnails"),
            QuestionOption(value="consistency", label="Staying consistent"),
            QuestionOption(value="ideas", label="Coming up with ideas"),
            QuestionOption(value="tech_setup", label="Camera/mic/software setup"),
        ],
    ),
    Question(
        key="time_availability",
        question="How much time can you realistically dedicate per week?",
        type="single",
        options=[
            QuestionOption(value="lt_2h", label="Less than 2 hours"),
            QuestionOption(value="2_5h", label="2–5 hours"),
            QuestionOption(value="5_10h", label="5–10 hours"),
            QuestionOption(value="10h_plus", label="10+ hours"),
        ],
    ),
    Question(
        key="experience_level",
        question="What's your experience level with YouTube so far?",
        type="single",
        options=[
            QuestionOption(value="brand_new", label="Brand new — no channel yet"),
            QuestionOption(value="have_channel_small", label="I have a channel, under 1,000 subs"),
            QuestionOption(value="have_channel_growing", label="I have a channel, 1,000+ subs and growing"),
        ],
    ),
    Question(
        key="goal",
        question="What's your main goal with YouTube?",
        type="single",
        options=[
            QuestionOption(value="monetization", label="Monetization / income"),
            QuestionOption(value="brand_awareness", label="Personal brand / business awareness"),
            QuestionOption(value="creative_outlet", label="Creative outlet / hobby"),
            QuestionOption(value="community", label="Building a community"),
        ],
    ),
    Question(
        key="video_length_preference",
        question="Do you prefer making short, snappy videos or longer in-depth ones?",
        type="single",
        options=[
            QuestionOption(value="shorts", label="Short-form (under 60s)"),
            QuestionOption(value="long", label="Long-form (8+ minutes)"),
            QuestionOption(value="mix", label="A mix of both"),
        ],
    ),
]


@router.get("/questions", response_model=QuestionsResponse)
def get_questions():
    return QuestionsResponse(questions=_QUESTIONS)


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
