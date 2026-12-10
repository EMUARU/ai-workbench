"""Eval harness: load fixed tasks and score model attempts.

Task files live in the private data repo. This package only knows their shape.
"""

from ai_workbench.evals.task import EvalTask, load_task

__all__ = ["EvalTask", "load_task"]
