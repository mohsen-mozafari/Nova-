"""Idempotent order/execution state machine for paper/live-compatible semantics."""
from __future__ import annotations
from enum import Enum

class ExecutionState(str,Enum):
    INTENT="INTENT"; SUBMITTING="SUBMITTING"; ACKNOWLEDGED="ACKNOWLEDGED"; OPEN="OPEN"; PARTIALLY_FILLED="PARTIALLY_FILLED"; FILLED="FILLED"; CANCELLED="CANCELLED"; REJECTED="REJECTED"; UNKNOWN="UNKNOWN"; CLOSED="CLOSED"

_ALLOWED={
    ExecutionState.INTENT:{ExecutionState.SUBMITTING,ExecutionState.CANCELLED},
    ExecutionState.SUBMITTING:{ExecutionState.ACKNOWLEDGED,ExecutionState.REJECTED,ExecutionState.UNKNOWN},
    ExecutionState.ACKNOWLEDGED:{ExecutionState.OPEN,ExecutionState.PARTIALLY_FILLED,ExecutionState.FILLED,ExecutionState.CANCELLED,ExecutionState.UNKNOWN},
    ExecutionState.OPEN:{ExecutionState.PARTIALLY_FILLED,ExecutionState.FILLED,ExecutionState.CANCELLED,ExecutionState.UNKNOWN},
    ExecutionState.PARTIALLY_FILLED:{ExecutionState.PARTIALLY_FILLED,ExecutionState.FILLED,ExecutionState.CANCELLED,ExecutionState.UNKNOWN},
    ExecutionState.FILLED:{ExecutionState.CLOSED},
    ExecutionState.CLOSED:set(), ExecutionState.CANCELLED:set(), ExecutionState.REJECTED:set(), ExecutionState.UNKNOWN:{ExecutionState.ACKNOWLEDGED,ExecutionState.OPEN,ExecutionState.PARTIALLY_FILLED,ExecutionState.FILLED,ExecutionState.CANCELLED,ExecutionState.UNKNOWN},
}
class ExecutionStateMachine:
    def __init__(self,state=ExecutionState.INTENT): self.state=ExecutionState(state)
    def transition(self,target):
        target=ExecutionState(target)
        if target not in _ALLOWED[self.state]: raise ValueError(f"invalid execution transition {self.state.value}->{target.value}")
        self.state=target; return self.state
