"""API-05 Agent group: agents, configurations, triggers, deployments, runs and memories; plus the
background tasks of UC-08-05 (tasks.py), whose table is schema agent's.

Public interface for other modules: `run_usage`, `agents_of_runs`, `turn_steps`, `asked_agent` and
`agent_names` (public.py)."""

from services.api.modules.agent import tasks, templates
from services.api.modules.agent.public import (
    agent_names,
    agents_of_runs,
    asked_agent,
    run_usage,
    turn_steps,
)
from services.api.modules.agent.routes import router

router.include_router(tasks.router)
router.include_router(templates.router)

__all__ = ["agent_names", "agents_of_runs", "asked_agent", "router", "run_usage", "turn_steps"]
