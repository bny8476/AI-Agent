import json
from pathlib import Path
from typing import Dict, List


class CharTokenizer:
    """Simple character-level tokenizer for TinyGPT CPU experiments."""

    def __init__(self, chars: List[str] | None = None) -> None:
        base = sorted(set(chars or []))
        self.itos: Dict[int, str] = {i: ch for i, ch in enumerate(base)}
        self.stoi: Dict[str, int] = {ch: i for i, ch in enumerate(base)}

    @property
    def vocab_size(self) -> int:
        return len(self.itos)

    def fit(self, text: str) -> "CharTokenizer":
        chars = sorted(set(text))
        self.itos = {i: ch for i, ch in enumerate(chars)}
        self.stoi = {ch: i for i, ch in enumerate(chars)}
        return self

    def encode(self, text: str) -> List[int]:
        return [self.stoi[c] for c in text if c in self.stoi]

    def decode(self, ids: List[int]) -> str:
        return "".join(self.itos.get(i, "") for i in ids)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps({"itos": self.itos}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str | Path) -> "CharTokenizer":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        tok = cls()
        tok.itos = {int(k): v for k, v in data["itos"].items()}
        tok.stoi = {v: int(k) for k, v in data["itos"].items()}
        return tok
