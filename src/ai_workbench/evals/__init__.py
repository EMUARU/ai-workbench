"""Eval task format: load and validate our own eval tasks.

Task files live in the private data repo. This package only knows their shape;
running, scoring and reports are done by promptfoo through OpenClaw.
"""

from ai_workbench.evals.task import EvalTask, load_task

__all__ = ["EvalTask", "load_task"]
