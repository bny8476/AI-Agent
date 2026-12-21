export interface FollowUpInput {
  content: string;
  ragUsed?: boolean;
  sources?: unknown[];
  isError?: boolean;
}

export function generateFollowUpSuggestions(input: FollowUpInput): string[] {
  if (input.isError) return [];
  const text = (input.content || "").trim();
  if (text.length < 20) return [];

  const lower = text.toLowerCase();
  if (
    lower.startsWith("error:") ||
    lower.startsWith("request failed") ||
    lower.startsWith("failed to ")
  ) {
    return [];
  }

  const suggestions: string[] = [];
  const hasCode = /```[\s\S]*?```/.test(text);
  const hasSources = Boolean(input.ragUsed || (input.sources && input.sources.length > 0));

  if (hasCode) {
    suggestions.push("Explain how this code works step by step");
    suggestions.push("Are there edge cases or improvements for this?");
  } else {
    suggestions.push("Can you give a practical example?");
    suggestions.push("Explain the key points in simpler terms");
  }

  if (hasSources) {
    suggestions.push("Summarize the key takeaways from these sources");
  } else if (!hasCode) {
    suggestions.push("What should I check next?");
  }

  return Array.from(new Set(suggestions)).slice(0, 3);
}
