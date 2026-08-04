from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import LearningRule


def apply_learning_rules(db: Session, value: str, rule_type: str) -> str:
    """Wendet bestätigte exakte Ersetzungen deterministisch an."""
    rules = db.scalars(select(LearningRule).where(LearningRule.rule_type == rule_type,
                                                  LearningRule.enabled.is_(True))).all()
    for rule in rules:
        if value.casefold() == rule.pattern.casefold():
            return rule.replacement
    return value
