from pathlib import Path
from typing import Tuple
import torch


def load_text_corpus(raw_dir: str | Path) -> str:
    texts = []
    for p in sorted(Path(raw_dir).glob("*.txt")):
        texts.append(p.read_text(encoding="utf-8"))
    return "\n".join(texts)


def get_batch(
    data: torch.Tensor, block_size: int, batch_size: int
) -> Tuple[torch.Tensor, torch.Tensor]:
    ix = torch.randint(len(data) - block_size, (batch_size,))
    x = torch.stack([data[i : i + block_size] for i in ix])
    y = torch.stack([data[i + 1 : i + block_size + 1] for i in ix])
    return x, y
