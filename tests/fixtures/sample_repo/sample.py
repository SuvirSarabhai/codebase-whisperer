from dataclasses import dataclass


@dataclass
class Config:
    name: str
    value: int = 42
    enabled: bool = True

class BaseService:
    def __init__(self, config: Config):
        self.config = config

    def get_name(self) -> str:
        return self.config.name

    def compute(self, x: int, y: int) -> int:
        return x + y

class UserService(BaseService):
    def __init__(self, config: Config, db_path: str):
        super().__init__(config)
        self.db_path = db_path

    def get_user(self, user_id: int) -> str | None:
        return f'user_{user_id}'

    def compute(self, x: int, y: int, z: int = 0) -> int:
        return super().compute(x, y) + z

def process_data(items: list[str], filter_empty: bool = True) -> list[str]:
    if filter_empty:
        items = [item for item in items if item]
    return [item.upper() for item in items]

def helper_function(x: int, y: int) -> int:
    return x * y

def calculate_total(base: int, tax: float = 0.1, discount: float = 0.0, fee: float = 0.0) -> float:
    return base * (1 + tax) * (1 - discount) + fee
