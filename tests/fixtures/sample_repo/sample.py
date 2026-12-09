"""Sample Python module for testing."""

import os
from typing import List, Optional
from dataclasses import dataclass


@dataclass
class Config:
    """Configuration dataclass."""
    name: str
    value: int = 42
    enabled: bool = True


class BaseService:
    """Base service class."""

    def __init__(self, config: Config):
        self.config = config

    def get_name(self) -> str:
        return self.config.name

    def compute(self, x: int, y: int) -> int:
        return x + y


class UserService(BaseService):
    """User service extending base."""

    def __init__(self, config: Config, db_path: str):
        super().__init__(config)
        self.db_path = db_path

    def get_user(self, user_id: int) -> Optional[str]:
        return f"user_{user_id}"

    def compute(self, x: int, y: int, z: int = 0) -> int:
        return super().compute(x, y) + z


def process_data(items: List[str], filter_empty: bool = True) -> List[str]:
    """Process a list of strings."""
    if filter_empty:
        items = [item for item in items if item]
    return [item.upper() for item in items]


def helper_function(x: int, y: int) -> int:
    """Simple helper."""
    return x * y


# This will be used for S03 testing - signature change
def calculate_total(base: int, tax: float = 0.1, discount: float = 0.0) -> float:
    """Calculate total with tax and discount."""
    return base * (1 + tax) * (1 - discount)