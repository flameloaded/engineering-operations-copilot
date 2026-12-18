from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from langchain_core.prompts import ChatPromptTemplate

from app.ai.prompts.enums import PromptName
from app.ai.prompts.system import build_engineering_prompt
from app.shared.constants import AI_ENGINEERING_PROMPT_VERSION


@dataclass(frozen=True, slots=True)
class PromptDefinition:
    """Represent a versioned application prompt."""

    name: PromptName
    version: str
    build_template: Callable[[], ChatPromptTemplate]


_PROMPTS: Final[Mapping[str, PromptDefinition]] = MappingProxyType(
    {
        PromptName.ENGINEERING_ASSISTANT.value: PromptDefinition(
            name=PromptName.ENGINEERING_ASSISTANT,
            version=AI_ENGINEERING_PROMPT_VERSION,
            build_template=build_engineering_prompt,
        ),
    }
)


def get_prompt(name: str) -> PromptDefinition:
    """Retrieve a registered application prompt."""

    definition = _PROMPTS.get(name)

    if definition is None:
        raise ValueError("The requested AI prompt is not supported.")

    return definition
