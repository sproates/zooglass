"""Local policy simulation. No object here confers deployment authority."""
from dataclasses import dataclass, replace
from enum import Enum


class Rejected(ValueError):
    pass


class Decision(Enum):
    APPROVE = 'approve'
    DENY = 'deny'


@dataclass(frozen=True)
class Review:
    run: str
    nonce: str
    candidate: str
    reviewer: str
    workflow: str
    environment: str = 'review'
    attempt: int = 1


@dataclass(frozen=True)
class Execution:
    """Simulated provider observations, independent of the workflow's own checks."""

    candidate: str
    workflow: str
    operation: str
    generation: int
    environment: str = 'writer'
    ref: str = 'refs/heads/main'
    dependencies: str = 'pinned-tools'
    repository: str = 'sproates/zooglass'
    event: str = 'workflow_dispatch'
    issuer: str = 'https://token.actions.githubusercontent.com'


@dataclass(frozen=True)
class Protection:
    online: bool = True
    bypass: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class Intent:
    candidate: str
    operation: str
    identity: tuple[str, str, int, int]


@dataclass(frozen=True)
class Observation:
    intent: Intent
    evidence: str


OPERATIONS = ('stage', 'github-draft', 'central', 'npm-candidate', 'github-public',
              'numbered', 'website-latest', 'github-latest', 'npm-latest', 'closeout')


class Authority:
    """One trusted registration and a simulated clock, shared across workers."""

    def __init__(self, registration, *, protection=Protection(), expires=100):
        self.review = registration
        self.protection = protection
        self.expires = expires
        self.now = 0
        self.decision = None
        self.generation = 1
        self.completed = []
        self.pending = None

    def decide(self, review, decision):
        if (self.decision is not None or review != self.review or review.attempt != 1
                or review.environment != 'review' or not isinstance(decision, Decision)
                or self.now >= self.expires):
            raise Rejected('Review does not match an unused first attempt')
        self.decision = decision

    def replace_worker(self):
        self.generation += 1

    def _check(self, execution):
        if (self.decision != Decision.APPROVE or self.now >= self.expires
                or len(self.completed) >= len(OPERATIONS)):
            raise Rejected('No active approval')
        expected = Execution(self.review.candidate, self.review.workflow,
                             OPERATIONS[len(self.completed)], self.generation)
        if execution != expected:
            raise Rejected('Independent deployment check refused the request')

    def reserve(self, execution):
        self._check(execution)
        if self.protection != Protection():
            raise Rejected('Independent protection is unavailable')
        if self.pending is not None:
            raise Rejected('Reconcile the existing intent')
        key = (self.review.run, self.review.nonce, len(self.completed), self.generation)
        self.pending = Intent(self.review.candidate, execution.operation, key)
        return self.pending

    def observe(self, execution, observation):
        self._check(execution)
        if (self.pending is None or observation.intent != self.pending
                or observation.evidence != 'verified'):
            raise Rejected('Missing intent or matching observation')
        self.completed.append(execution.operation)
        self.pending = None


def simulate(candidate, observations, decision):
    """Replace the worker after npm submission. Preserve the original reservation."""
    review = Review('run-1', 'nonce-1', candidate, 'maintainer', 'reviewed-workflow')
    authority = Authority(review)
    authority.decide(review, decision)
    trace = [decision.value]
    for operation in OPERATIONS:
        execution = Execution(candidate, review.workflow, operation, authority.generation)
        try:
            intent = authority.reserve(execution)
        except Rejected:
            if decision == Decision.DENY and not authority.completed and authority.pending is None:
                return trace + ['blocked before reservation']
            raise
        trace.append('reserve ' + operation)
        if operation == 'npm-candidate':
            authority.replace_worker()
            try:
                authority.observe(execution, Observation(intent, 'verified'))
            except Rejected:
                trace.append('old worker fenced')
            else:
                raise AssertionError('Old worker advanced the release')
            execution = replace(execution, generation=authority.generation)
        authority.observe(execution, Observation(intent, observations.get(operation)))
        trace.append(f'worker {authority.generation} observed {operation}')
    return trace
