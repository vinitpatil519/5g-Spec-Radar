"""A stand-in for the model that replays written answers, for tests and the offline example."""

import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedModel(BaseChatModel):
    """script maps an answer format, such as "Findings", to possible replies.

    The first reply whose "when" text is in the question wins. Its "calls" are made first.
    """

    script: dict[str, list[dict[str, Any]]]

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **options: Any) -> Any:
        return self.bind(tools=tools, **options)

    def _generate(self, messages: list[BaseMessage], *_: Any, **options: Any) -> ChatResult:
        question = str(messages[1].content)
        replies = self.script[options["response_format"].__name__]
        reply = next(r for r in replies if r.get("when", "") in question)
        if reply.get("calls") and not isinstance(messages[-1], ToolMessage):
            calls = [{**call, "id": f"call-{i}"} for i, call in enumerate(reply["calls"])]
            message = AIMessage("", tool_calls=calls)
        else:
            message = AIMessage(json.dumps(reply["answer"]))
        message.response_metadata = {"stop_reason": reply.get("stop_reason", "end_turn")}
        return ChatResult(generations=[ChatGeneration(message=message)])
