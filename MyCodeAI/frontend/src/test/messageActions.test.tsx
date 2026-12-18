import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AssistantActionBar } from "../components/Chat/MessageActions";

describe("MessageActions", () => {
  it("renders all action buttons and invokes callbacks", async () => {
    const user = userEvent.setup();
    const onFeedback = vi.fn();
    const onCopy = vi.fn();
    const onShare = vi.fn();
    const onRegenerate = vi.fn();
    const onMore = vi.fn();

    render(
      <AssistantActionBar
        onFeedback={onFeedback}
        onCopy={onCopy}
        onShare={onShare}
        onRegenerate={onRegenerate}
        onMore={onMore}
      />
    );

    await user.click(screen.getByTitle("Good response"));
    expect(onFeedback).toHaveBeenCalledWith("good");

    await user.click(screen.getByTitle("Bad response"));
    expect(onFeedback).toHaveBeenCalledWith("bad");

    await user.click(screen.getByTitle("Copy"));
    expect(onCopy).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTitle("Share"));
    expect(onShare).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTitle("Regenerate"));
    expect(onRegenerate).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTitle("More"));
    expect(onMore).toHaveBeenCalledTimes(1);
  });

  it("prevents actions when disabled", async () => {
    const user = userEvent.setup();
    const onFeedback = vi.fn();
    const onCopy = vi.fn();
    const onRegenerate = vi.fn();

    render(
      <AssistantActionBar
        disabled
        onFeedback={onFeedback}
        onCopy={onCopy}
        onRegenerate={onRegenerate}
      />
    );

    await user.click(screen.getByTitle("Good response"));
    await user.click(screen.getByTitle("Copy"));
    await user.click(screen.getByTitle("Regenerate"));

    expect(onFeedback).not.toHaveBeenCalled();
    expect(onCopy).not.toHaveBeenCalled();
    expect(onRegenerate).not.toHaveBeenCalled();
  });

  it("does not throw when optional callbacks are omitted", async () => {
    const user = userEvent.setup();
    render(<AssistantActionBar />);

    await user.click(screen.getByTitle("Good response"));
    await user.click(screen.getByTitle("Bad response"));
    await user.click(screen.getByTitle("Copy"));
    await user.click(screen.getByTitle("Share"));
    await user.click(screen.getByTitle("Regenerate"));
    await user.click(screen.getByTitle("More"));
  });
});
