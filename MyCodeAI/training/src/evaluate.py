import time
import torch

from training.src.model import TinyGPT, TinyGPTConfig
from training.src.tokenizer import CharTokenizer


def evaluate_checkpoint(
    checkpoint_path: str = "training/checkpoints/tiny_gpt.pt",
    tokenizer_path: str = "training/tokenizer/char_tokenizer.json",
    prompt: str = "def add(",
    max_new_tokens: int = 60,
) -> dict:
    tokenizer = CharTokenizer.load(tokenizer_path)
    ckpt = torch.load(checkpoint_path, map_location="cpu")
    cfg = TinyGPTConfig(**ckpt["config"])
    model = TinyGPT(cfg)
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    idx = torch.tensor([tokenizer.encode(prompt)], dtype=torch.long)
    t0 = time.perf_counter()
    out = model.generate(idx, max_new_tokens=max_new_tokens)
    elapsed = time.perf_counter() - t0
    text = tokenizer.decode(out[0].tolist())
    return {
        "prompt": prompt,
        "generated": text,
        "tokens_per_sec": round(max_new_tokens / max(elapsed, 1e-6), 2),
    }


if __name__ == "__main__":
    print(evaluate_checkpoint())
