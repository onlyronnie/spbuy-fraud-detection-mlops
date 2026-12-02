"""Synthetic infrastructure tasks; never graded student models."""

from scripts.demo_training_contract import run_demo
from src.ml.training_contract import failure_result


def success(request):
    return run_demo(request)


def failure(request):
    return failure_result(request, 'FORCED_DEMONSTRATION_FAILURE')
