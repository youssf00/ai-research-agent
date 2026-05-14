"""
BaseAgent: a ReAct agent with decorator-based observability.
"""

import asyncio
import json

import structlog
from litellm import acompletion, completion_cost
from pydantic import ValidationError

from src.agent.prompts import DEFAULT_SYSTEM_PROMPT
from src.config import settings
from src.observability.detectors import LoopDetector
from src.observability.observe import observe, propagate_attributes

logger = structlog.get_logger()


class BaseAgent:

    def __init__(
        self,
        model: str | None = None,
        max_steps: int = 10,
        agent_name: str = "BaseAgent",
        verbose: bool = True,
        system_prompt: str | None = None,
        tools: list | None = None,
    ):
        self.model = model or settings.model_name
        self.max_steps = max_steps
        self.agent_name = agent_name
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.verbose = verbose
        self.tools = tools or []
        self.tools_schema = [tool.to_openai_schema() for tool in self.tools]
        self.loop_detector = LoopDetector()

    @observe(name="agent_run", as_type="agent")
    async def run(self, user_query: str) -> dict:
        with propagate_attributes(metadata={"user_query": user_query}):
            messages = [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_query},
            ]

            total_cost = 0.0

            for step in range(self.max_steps):
                response = await acompletion(
                    model=self.model,
                    messages=messages,
                    tools=self.tools_schema if self.tools_schema else None,
                    temperature=0,
                )

                try:
                    total_cost += completion_cost(response)
                except Exception:
                    pass

                msg = response.choices[0].message

                if not msg.tool_calls:
                    return {
                        "output": msg.content,
                        "steps": step + 1,
                        "cost_usd": total_cost,
                    }

                messages.append(msg.model_dump())

                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments)
                    result = await self._execute_tool(tc.function.name, args)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result,
                    })

            return {
                "output": "Max steps reached without final answer.",
                "steps": self.max_steps,
                "cost_usd": total_cost,
            }

    @observe(name="tool_call", as_type="tool")
    async def _execute_tool(self, tool_name: str, arguments: dict) -> str:
        loop_check = self.loop_detector.check_tool_call(tool_name, json.dumps(arguments))
        if loop_check.is_looping:
            logger.warning(
                "loop_detected",
                tool=tool_name,
                strategy=loop_check.strategy,
                message=loop_check.message,
            )
            return f"SYSTEM: {loop_check.message} (Detection: {loop_check.strategy})"

        tool = next((t for t in self.tools if t.name == tool_name), None)
        if not tool:
            logger.error("tool_not_found", tool=tool_name)
            return f"Error: Tool '{tool_name}' not found on this agent."

        try:
            result = str(await asyncio.to_thread(tool.execute, **arguments))
        except ValidationError as e:
            logger.warning("tool_validation_failed", tool=tool_name, error=str(e))
            result = f"Error: Tool arguments validation failed. {e}"
        except Exception as e:
            logger.error("tool_execution_failed", tool=tool_name, error=str(e))
            result = f"Error: {type(e).__name__}: {e}"

        return result