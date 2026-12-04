import torch

from training.src.model import TinyGPT, TinyGPTConfig
from training.src.tokenizer import CharTokenizer


def generate_text(
    prompt: str,
    checkpoint_path: str = "training/checkpoints/tiny_gpt.pt",
    tokenizer_path: str = "training/tokenizer/char_tokenizer.json",
    max_new_tokens: int = 80,
) -> str:
    tokenizer = CharTokenizer.load(tokenizer_path)
    ckpt = torch.load(checkpoint_path, map_location="cpu")
    cfg = TinyGPTConfig(**ckpt["config"])
    model = TinyGPT(cfg)
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    encoded = tokenizer.encode(prompt) or [0]
    idx = torch.tensor([encoded], dtype=torch.long)
    out = model.generate(idx, max_new_tokens=max_new_tokens)
    return tokenizer.decode(out[0].tolist())
