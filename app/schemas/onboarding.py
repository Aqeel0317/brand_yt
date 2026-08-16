from pydantic import BaseModel, Field


class QuestionOption(BaseModel):
    value: str
    label: str


class Question(BaseModel):
    key: str
    question: str
    type: str  # "single" | "multi" | "text"
    options: list[QuestionOption] = []
    helper: str | None = None
    audience: list[str] = Field(default_factory=list)
    priority: int = 0

    # --- Branching (makes this a real decision-tree chatbot) ---
    # For "single" questions: maps the chosen option value -> the key of
    # the question that should be asked next. Falls back to `next_default`
    # if the chosen value isn't in the map.
    next_map: dict[str, str] = Field(default_factory=dict)
    # Used for "multi"/"text" questions, and as the fallback for "single"
    # questions. `None` (absent) means "submit the onboarding answers now".
    next_default: str | None = None


class QuestionsResponse(BaseModel):
    questions: list[Question]


class NextQuestionResponse(BaseModel):
    # `None` signals "the tree ends here, submit the answers now".
    question: Question | None = None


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
