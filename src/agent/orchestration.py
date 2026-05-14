"""
Multi-agent orchestration layer.
Sequential chain: Researcher → Analyst → Writer
"""
import asyncio
from src.agent.base import BaseAgent
from src.agent.prompts import (
    ANALYST_PROMPT,
    FACT_CHECKER_PROMPT,
    PLANNER_PROMPT,
    RESEARCHER_PROMPT,
    WRITER_PROMPT,
)
from src.config import settings
from src.tools.registry import registry


class OrchestratorAgent:
    """
    Sequential multi-agent pipeline:
    Researcher → Analyst → Writer
    """

    def __init__(self, model: str = None, max_steps: int = 10):
        resolved_model = model or settings.model_name
        research_tools = registry.get_tools_by_category("research")

        self.researcher = BaseAgent(
            model=resolved_model,
            max_steps=max_steps,
            agent_name="Researcher",
            system_prompt=RESEARCHER_PROMPT,
            tools=research_tools,
        )

        self.analyst = BaseAgent(
            model=resolved_model,
            max_steps=max_steps,
            agent_name="Analyst",
            system_prompt=ANALYST_PROMPT,
            tools=[],
        )

        self.writer = BaseAgent(
            model=resolved_model,
            max_steps=max_steps,
            agent_name="Writer",
            system_prompt=WRITER_PROMPT,
            tools=[],
        )

    async def run(self, query: str) -> dict:
        # Step 1: Research
        research_result = await self.researcher.run(query)
        research_output = research_result["output"]

        # Step 2: Analyze
        analyst_result = await self.analyst.run(
            f"Analyze this research:\n{research_output}"
        )
        analyst_output = analyst_result["output"]

        # Step 3: Write final report
        writer_result = await self.writer.run(
            f"Write a report based on:\nResearch: {research_output}\nAnalysis: {analyst_output}"
        )

        return {
            "answer": writer_result["output"],
            "metadata": {
                "research_steps": research_result["steps"],
                "analyst_steps": analyst_result["steps"],
                "writer_steps": writer_result["steps"],
                "total_cost_usd": (
                    research_result["cost_usd"]
                    + analyst_result["cost_usd"]
                    + writer_result["cost_usd"]
                ),
            },
        }