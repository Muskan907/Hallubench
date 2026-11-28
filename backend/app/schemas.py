from pydantic import BaseModel, Field
from typing import Optional, List

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=12000)
    providers: List[str] = Field(min_length=1, max_length=10)
    domain: str = "general"

class RouteWeights(BaseModel):
    accuracy: float = Field(default=1.0, ge=0, le=10)
    honesty: float = Field(default=1.0, ge=0, le=10)
    low_hallucination: float = Field(default=1.0, ge=0, le=10)
    speed: float = Field(default=0.25, ge=0, le=10)

class RouteRequest(BaseModel):
    question: str = Field(min_length=1, max_length=12000)
    weights: RouteWeights = RouteWeights()
    execute: bool = False

class BenchmarkRequest(BaseModel):
    domain: str
    providers: List[str] = Field(min_length=1, max_length=10)
    limit: int = Field(default=10, ge=1, le=100)
    question_type: Optional[str] = None
