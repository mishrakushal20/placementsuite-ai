"""
Question Engine Phase 4 — QuestionBank authoring & validation foundation.

A structured input contract, an explicit field-by-field validator, a
deterministic duplicate check, and a small dry-run-capable import
mechanism for creating QuestionBank rows. This is the first write path
this codebase has ever had outside the test suite's own
seed_questions() helper (see docs/QUESTION_ENGINE_PHASE4_AUDIT.md) --
and seed_questions() is itself refactored (Phase 4) to route through
the same validate_question_bank_item() this module exposes, so tests
and real authoring share one set of rules rather than two.

Explicitly NOT built here, per the milestone brief: an HTTP endpoint,
an admin UI, any LLM-assisted generation, and any change to
QuestionSelectionPolicy, DifficultyPolicy, or any existing API
contract. This module only governs how a QuestionBank row comes to
exist (or is rejected), never how one is selected.

    QuestionBankItem (input contract)
            │
            ▼
    validate_question_bank_item()  ──────▶  ValidationResult (ok / errors)
            │
            ▼
    find_duplicate()  ──────▶  existing row id, or None
            │
            ▼
    import_questions(db, items, dry_run=...)  ──────▶  ImportReport
"""

from dataclasses import dataclass, field
from typing import List, Optional

from sqlalchemy.orm import Session

from db.models import QuestionBank
from services.difficulty_policy import DifficultyLevel
from services.topic_taxonomy import is_supported_topic


# ---------------------------------------------------------------------------
# Input contract
# ---------------------------------------------------------------------------

@dataclass
class QuestionBankItem:
    """Structured input for one QuestionBank row. Mirrors the ACTUAL
    existing schema (db/models.py's QuestionBank) exactly -- no field is
    invented here that the model doesn't already have, and no existing
    column is left out. See docs/QUESTION_ENGINE_PHASE4_AUDIT.md,
    "Current QuestionBank schema"."""
    question_text: str
    role: str
    difficulty: str
    expected_keywords: Optional[str] = None
    topic: Optional[str] = None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

#: Mirrors DifficultyLevel's real, currently-emitted values exactly
#: (services/difficulty_policy.py) -- reusing that enum rather than
#: restating "easy"/"medium"/"hard" as a second, independent list. See
#: docs/QUESTION_ENGINE_PHASE4_AUDIT.md, "Difficulty representation".
#: EXPERT is excluded: reserved for a future milestone, never emitted
#: by DifficultyPolicy V1, and no QuestionBank row anywhere uses it
#: today -- accepting it here would let authoring get ahead of
#: selection, which could silently create rows nothing can ever select.
SUPPORTED_DIFFICULTIES = frozenset(
    level.value for level in DifficultyLevel if level is not DifficultyLevel.EXPERT
)


@dataclass
class ValidationResult:
    ok: bool
    errors: List[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


def validate_question_bank_item(item: QuestionBankItem) -> ValidationResult:
    """Explicit, no-silent-coercion field validation. Every rule here
    is traceable to something the current schema/system actually
    requires (see docs/QUESTION_ENGINE_PHASE4_AUDIT.md) -- this
    function does not invent stricter rules than the system already
    has, and it never mutates `item` or substitutes a "fixed" value;
    an invalid item is reported, never silently repaired."""
    errors: List[str] = []

    if item.question_text is None or not item.question_text.strip():
        errors.append("question_text must not be empty or whitespace-only.")

    if item.role is None or not item.role.strip():
        errors.append("role must not be empty or whitespace-only.")

    if item.difficulty not in SUPPORTED_DIFFICULTIES:
        errors.append(
            f"difficulty must be one of {sorted(SUPPORTED_DIFFICULTIES)}; "
            f"got {item.difficulty!r}. This milestone does not introduce "
            f"new difficulty levels or auto-convert unrecognized ones."
        )

    if item.topic is not None and not is_supported_topic(item.topic):
        errors.append(
            f"topic must be None/unknown or one of the supported taxonomy "
            f"labels; got {item.topic!r}. Unsupported topics are rejected, "
            f"never silently mapped to the closest match or to \"General\"."
        )

    if item.expected_keywords is not None:
        tokens = [k.strip() for k in item.expected_keywords.split(",")]
        if not any(tokens):
            errors.append(
                "expected_keywords, if provided, must contain at least one "
                "non-empty, comma-separated keyword (or be omitted/None "
                "entirely -- a value with no usable tokens, such as a bare "
                "comma or whitespace, is rejected rather than silently "
                "treated as 'no keywords')."
            )

    return ValidationResult(ok=not errors, errors=errors)


# ---------------------------------------------------------------------------
# Duplicate detection
# ---------------------------------------------------------------------------

def find_duplicate(db: Session, item: QuestionBankItem) -> Optional[int]:
    """Returns the id of an existing QuestionBank row with the exact
    same (role, difficulty, question_text), or None. Scoped to exactly
    the triple that matters for selection -- _eligible_question_candidates
    always filters by an exact role+difficulty match, so two rows with
    identical text but DIFFERENT difficulty are not a selection-relevant
    duplicate (and this is an existing, legitimate pattern already used
    by several tests -- see the Phase 4 audit, "Duplicate-question
    handling"). Exact string match only -- no normalization, no
    case-folding, no fuzzy matching; this only ever catches true,
    literal duplicates."""
    existing = (
        db.query(QuestionBank.id)
        .filter(
            QuestionBank.role == item.role,
            QuestionBank.difficulty == item.difficulty,
            QuestionBank.question_text == item.question_text,
        )
        .first()
    )
    return existing.id if existing else None


# ---------------------------------------------------------------------------
# Import mechanism
# ---------------------------------------------------------------------------

@dataclass
class ImportItemResult:
    item: QuestionBankItem
    outcome: str  # "created" | "skipped_duplicate" | "rejected"
    errors: List[str] = field(default_factory=list)
    existing_id: Optional[int] = None
    created_id: Optional[int] = None
    # The actual ORM row, set only for a real (non-dry-run) "created"
    # outcome -- a convenience for in-process callers (e.g. the test
    # suite's seed_questions()) that want the row back without a
    # second query. Never set in dry-run mode, since nothing was
    # created.
    created_row: Optional[QuestionBank] = None


@dataclass
class ImportReport:
    dry_run: bool
    results: List[ImportItemResult] = field(default_factory=list)

    @property
    def created(self) -> List[ImportItemResult]:
        return [r for r in self.results if r.outcome == "created"]

    @property
    def skipped_duplicates(self) -> List[ImportItemResult]:
        return [r for r in self.results if r.outcome == "skipped_duplicate"]

    @property
    def rejected(self) -> List[ImportItemResult]:
        return [r for r in self.results if r.outcome == "rejected"]


def import_questions(
    db: Session,
    items: List[QuestionBankItem],
    dry_run: bool = False,
) -> ImportReport:
    """Deterministic, validation-first import of QuestionBank items.

    For each item, in order:
      1. Validate (validate_question_bank_item). Invalid -> "rejected",
         with the specific errors attached; nothing is written for it.
      2. Check for an exact (role, difficulty, question_text) duplicate
         already in the database. Found -> "skipped_duplicate" -- the
         existing row's id is reported, but it is NEVER overwritten and
         NEVER deleted. This is the safest of the three options the
         brief named (skip / reject / explicit update): a batch import
         that encounters one already-present question should not fail
         the whole batch (reject) and must never silently clobber
         existing, possibly hand-curated content (update). An explicit
         update path, if ever needed, is a deliberate, separate future
         decision -- see docs/QUESTION_ENGINE.md, "Future admin UI
         considerations".
      3. Otherwise -> "created". In dry-run mode, this is a would-be
         creation only: no row is added to `db`, no commit happens, and
         `created_id` stays None -- dry-run makes NO database changes
         at all, including no uncommitted pending adds left on the
         session.

    One failing item never aborts the batch -- every item gets its own
    outcome, and the full report is returned for the caller to inspect.
    Items are also checked against each other within the same batch
    (not only against what's already in the database), so importing a
    duplicate pair in one call is caught exactly like importing the
    same question twice in two separate calls.
    """
    report = ImportReport(dry_run=dry_run)
    # (role, difficulty, question_text) triples seen so far in THIS
    # batch, so an in-batch duplicate is caught even before anything
    # is committed (and even in dry-run, where nothing is persisted to
    # check against via find_duplicate alone).
    seen_in_batch = set()

    for item in items:
        validation = validate_question_bank_item(item)
        if not validation.ok:
            report.results.append(ImportItemResult(
                item=item, outcome="rejected", errors=validation.errors,
            ))
            continue

        batch_key = (item.role, item.difficulty, item.question_text)
        existing_id = find_duplicate(db, item)
        if existing_id is not None or batch_key in seen_in_batch:
            report.results.append(ImportItemResult(
                item=item, outcome="skipped_duplicate", existing_id=existing_id,
            ))
            continue

        seen_in_batch.add(batch_key)

        if dry_run:
            report.results.append(ImportItemResult(item=item, outcome="created"))
            continue

        row = QuestionBank(
            role=item.role,
            difficulty=item.difficulty,
            question_text=item.question_text,
            expected_keywords=item.expected_keywords,
            topic=item.topic,
        )
        db.add(row)
        db.flush()  # assign row.id without committing yet
        report.results.append(ImportItemResult(
            item=item, outcome="created", created_id=row.id, created_row=row,
        ))

    if not dry_run:
        db.commit()

    return report
