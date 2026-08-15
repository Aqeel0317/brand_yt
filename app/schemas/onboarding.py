from pydantic import BaseModel, Field


class QuestionOption(BaseModel):
    value: str
    label: str


class Question(BaseModel):
    key: str
    question: str
    type: str  # "single" | "multi" | "text"
    options: list[QuestionOption] = []


class QuestionsResponse(BaseModel):
    questions: list[Question]


class OnboardingSubmitRequest(BaseModel):
    # Free-form map of question key -> answer (string, or list of strings
    # for multi-select questions). Kept loose so the frontend's quiz can
    # evolve without breaking the API contract.
    answers: dict = Field(default_factory=dict)


class NicheSuggestion(BaseModel):
    niche: str
    angle: str
    why_it_fits: str
    example_video_ideas: list[str] = []
    difficulty: str | None = None  # "beginner" | "intermediate" | "advanced"


class OnboardingResult(BaseModel):
    strengths: list[str]
    weaknesses: list[str]
    interests: list[str]
    suggested_niches: list[NicheSuggestion]
