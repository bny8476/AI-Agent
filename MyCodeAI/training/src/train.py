from pathlib import Path
import torch

from training.src.dataset import get_batch, load_text_corpus
from training.src.model import TinyGPT, TinyGPTConfig
from training.src.tokenizer import CharTokenizer


def train(
    raw_dir: str = "training/data/raw",
    checkpoint_path: str = "training/checkpoints/tiny_gpt.pt",
    tokenizer_path: str = "training/tokenizer/char_tokenizer.json",
    max_iters: int = 200,
    batch_size: int = 8,
    block_size: int = 64,
    lr: float = 1e-3,
) -> None:
    text = load_text_corpus(raw_dir)
    tokenizer = CharTokenizer().fit(text)
    Path(tokenizer_path).parent.mkdir(parents=True, exist_ok=True)
    tokenizer.save(tokenizer_path)

    data = torch.tensor(tokenizer.encode(text), dtype=torch.long)
    split = int(0.9 * len(data))
    train_data, val_data = data[:split], data[split:]

    cfg = TinyGPTConfig(vocab_size=tokenizer.vocab_size, block_size=block_size)
    model = TinyGPT(cfg)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr)

    for step in range(max_iters):
        xb, yb = get_batch(train_data, block_size, batch_size)
        _, loss = model(xb, yb)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()

        if step % 50 == 0 or step == max_iters - 1:
            with torch.no_grad():
                vx, vy = get_batch(val_data, min(block_size, len(val_data) - 1), batch_size)
                _, vloss = model(vx, vy)
            print(f"step={step} train_loss={loss.item():.4f} val_loss={vloss.item():.4f}")

    Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"model_state": model.state_dict(), "config": cfg.__dict__}, checkpoint_path)


if __name__ == "__main__":
    train()
