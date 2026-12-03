import { useEffect, useId, useRef, useState } from "react";

export interface EffortLevel {
  id: string;
  label: string;
  hint?: string;
}

export interface ModelOption {
  id: string;
  name: string;
  description?: string;
  efforts: EffortLevel[];
  defaultEffort?: string;
}

export interface ModelSelection {
  model: string;
  effort: string;
}

interface AIModelSelectorProps {
  models?: ModelOption[];
  value?: ModelSelection;
  onChange?: (value: ModelSelection) => void;
  popoverSide?: "top" | "bottom";
}

const LOW: EffortLevel = {
  id: "low",
  label: "Low",
  hint: "Answers right away. Best for quick edits and lookups.",
};
const MEDIUM: EffortLevel = {
  id: "medium",
  label: "Medium",
  hint: "Thinks briefly first. A good default for most work.",
};
const HIGH: EffortLevel = {
  id: "high",
  label: "High",
  hint: "Thinks longer on hard problems. Slower, uses more tokens.",
};
const MAX: EffortLevel = {
  id: "max",
  label: "Max",
  hint: "No limit on thinking. For the hardest tasks only.",
};

export const DEMO_MODELS: ModelOption[] = [
  {
    id: "opus",
    name: "Claude Opus 5.5",
    description: "Most capable, for complex work",
    efforts: [LOW, MEDIUM, HIGH, MAX],
    defaultEffort: "high",
  },
  {
    id: "sonnet",
    name: "Claude Sonnet 5.5",
    description: "Fast and capable for everyday tasks",
    efforts: [LOW, MEDIUM, HIGH],
    defaultEffort: "medium",
  },
  {
    id: "haiku",
    name: "Claude Haiku 5.5",
    description: "Fastest, for quick answers",
    efforts: [LOW, MEDIUM],
    defaultEffort: "low",
  },
  {
    id: "gpt",
    name: "GPT-5.6",
    description: "Strong at agentic coding",
    efforts: [
      { id: "minimal", label: "Minimal", hint: "Skips reasoning almost entirely. Lowest latency." },
      LOW,
      MEDIUM,
      HIGH,
    ],
    defaultEffort: "medium",
  },
];

const CLAUDE_MARK = (
  <svg aria-hidden="true" fill="#D97757" viewBox="0 0 256 257" width="14" height="14">
    <path d="m50.228 170.321 50.357-28.257.843-2.463-.843-1.361h-2.462l-8.426-.518-28.775-.778-24.952-1.037-24.175-1.296-6.092-1.297L0 125.796l.583-3.759 5.12-3.434 7.324.648 16.202 1.101 24.304 1.685 17.629 1.037 26.118 2.722h4.148l.583-1.685-1.426-1.037-1.101-1.037-25.147-17.045-27.22-18.017-14.258-10.37-7.713-5.25-3.888-4.925-1.685-10.758 7-7.713 9.397.649 2.398.648 9.527 7.323 20.35 15.75L94.817 91.9l3.889 3.24 1.555-1.102.195-.777-1.75-2.917-14.453-26.118-15.425-26.572-6.87-11.018-1.814-6.61c-.648-2.723-1.102-4.991-1.102-7.778l7.972-10.823L71.42 0 82.05 1.426l4.472 3.888 6.61 15.101 10.694 23.786 16.591 32.34 4.861 9.592 2.592 8.879.973 2.722h1.685v-1.556l1.36-18.211 2.528-22.36 2.463-28.776.843-8.1 4.018-9.722 7.971-5.25 6.222 2.981 5.12 7.324-.713 4.73-3.046 19.768-5.962 30.98-3.889 20.739h2.268l2.593-2.593 10.499-13.934 17.628-22.036 7.778-8.749 9.073-9.657 5.833-4.601h11.018l8.1 12.055-3.628 12.443-11.342 14.388-9.398 12.184-13.48 18.147-8.426 14.518.778 1.166 2.01-.194 30.46-6.481 16.462-2.982 19.637-3.37 8.88 4.148.971 4.213-3.5 8.62-20.998 5.184-24.628 4.926-36.682 8.685-.454.324.519.648 16.526 1.555 7.065.389h17.304l32.21 2.398 8.426 5.574 5.055 6.805-.843 5.184-12.962 6.611-17.498-4.148-40.83-9.721-14-3.5h-1.944v1.167l11.666 11.406 21.387 19.314 26.767 24.887 1.36 6.157-3.434 4.86-3.63-.518-23.526-17.693-9.073-7.972-20.545-17.304h-1.36v1.814l4.73 6.935 25.017 37.59 1.296 11.536-1.814 3.76-6.481 2.268-7.13-1.297-14.647-20.544-15.1-23.138-12.185-20.739-1.49.843-7.194 77.448-3.37 3.953-7.778 2.981-6.48-4.925-3.436-7.972 3.435-15.749 4.148-20.544 3.37-16.333 3.046-20.285 1.815-6.74-.13-.454-1.49.194-15.295 20.999-23.267 31.433-18.406 19.702-4.407 1.75-7.648-3.954.713-7.064 4.277-6.286 25.47-32.405 15.36-20.092 9.917-11.6-.065-1.686h-.583L44.07 198.125l-12.055 1.555-5.185-4.86.648-7.972 2.463-2.593 20.35-13.999-.064.065Z" />
  </svg>
);

function ModelMark({ model }: { model: ModelOption }) {
  if (model.name.startsWith("Claude")) return CLAUDE_MARK;
  return (
    <span className="flex size-3.5 items-center justify-center rounded-full bg-zinc-900 font-semibold text-[9px] text-white">
      {model.name.charAt(0)}
    </span>
  );
}

function EffortGlyph({ count, level }: { count: number; level: number }) {
  return (
    <span aria-hidden="true" className="flex h-3 items-end gap-[2px]">
      {Array.from({ length: count }, (_, i) => (
        <span
          key={i}
          className={`w-[3px] rounded-[1px] transition-colors duration-200 ${
            i <= level ? "bg-orange-500" : "bg-zinc-300"
          }`}
          style={{ height: `${((i + 1) / count) * 100}%` }}
        />
      ))}
    </span>
  );
}

export function AIModelSelector({
  models = DEMO_MODELS,
  value: valueProp,
  onChange,
  popoverSide = "top",
}: AIModelSelectorProps) {
  const first = models[0];
  const [inner, setInner] = useState<ModelSelection>({
    model: first.id,
    effort: first.defaultEffort ?? first.efforts[0].id,
  });
  const value = valueProp ?? inner;
  const model = models.find((item) => item.id === value.model) ?? first;
  const level = Math.max(
    0,
    model.efforts.findIndex((e) => e.id === value.effort)
  );
  const effort = model.efforts[level];

  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  const commit = (next: ModelSelection) => {
    if (valueProp === undefined) setInner(next);
    onChange?.(next);
  };

  const pickModel = (next: ModelOption) => {
    const nextEffort = next.efforts.some((e) => e.id === value.effort)
      ? value.effort
      : next.defaultEffort ?? next.efforts[0].id;
    commit({ model: next.id, effort: nextEffort });
  };

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="relative" ref={rootRef}>
      <button
        type="button"
        aria-controls={panelId}
        aria-expanded={open}
        data-name="Widget/Model Selector"
        onClick={() => setOpen((c) => !c)}
        className="flex h-8 items-center gap-2 rounded-full px-2.5 text-xs text-zinc-700 hover:bg-black/5 transition-colors cursor-pointer"
      >
        <span className="flex size-3.5 shrink-0 items-center justify-center">
          <ModelMark model={model} />
        </span>
        <span className="font-medium whitespace-nowrap">{model.name}</span>
        <span className="flex items-center gap-1.5 text-zinc-500 whitespace-nowrap">
          <EffortGlyph count={model.efforts.length} level={level} />
          {effort?.label}
        </span>
        <span className={`text-[10px] opacity-60 transition-transform ${open ? "rotate-180" : ""}`}>
          ▾
        </span>
      </button>

      {open && (
        <div
          id={panelId}
          data-name="ModelSelector/Popover"
          className={`absolute left-0 z-30 w-80 max-w-[calc(100vw-2rem)] rounded-2xl bg-white p-1 shadow-[0_8px_24px_-8px_rgb(0_0_0/0.18)] ring-1 ring-black/10 ${
            popoverSide === "bottom" ? "top-full mt-2" : "bottom-full mb-2"
          }`}
        >
          <div role="radiogroup" aria-label="Model">
            {models.map((option) => {
              const selected = option.id === model.id;
              return (
                <button
                  key={option.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  onClick={() => pickModel(option)}
                  className="flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left hover:bg-zinc-100 cursor-pointer"
                >
                  <span className="flex size-4 shrink-0 items-center justify-center self-start pt-0.5">
                    <ModelMark model={option} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm text-zinc-900">{option.name}</span>
                    {option.description && (
                      <span className="block truncate text-xs text-zinc-500">
                        {option.description}
                      </span>
                    )}
                  </span>
                  <span className="size-4 shrink-0 text-xs text-zinc-900">
                    {selected ? "✓" : ""}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="mx-1.5 my-1 border-t border-zinc-100" />

          <div className="px-1.5 pt-1.5 pb-2">
            <div className="mb-2 flex items-baseline justify-between">
              <p className="font-medium text-xs text-zinc-900">Effort</p>
              <p className="text-[11px] text-zinc-400">Click to adjust</p>
            </div>
            <div className="relative flex h-8 rounded-full bg-zinc-100 p-0.5">
              <span
                aria-hidden="true"
                className="absolute inset-y-0.5 left-0.5 rounded-full bg-white shadow-sm ring-1 ring-black/5 transition-all duration-200"
                style={{
                  transform: `translateX(${level * 100}%)`,
                  width: `calc(${100 / model.efforts.length}% - 2px)`,
                }}
              />
              {model.efforts.map((eff) => (
                <button
                  key={eff.id}
                  type="button"
                  onClick={() => commit({ model: model.id, effort: eff.id })}
                  className={`relative z-10 flex-1 text-xs cursor-pointer ${
                    eff.id === effort?.id ? "font-medium text-zinc-900" : "text-zinc-500"
                  }`}
                >
                  {eff.label}
                </button>
              ))}
            </div>
            {effort?.hint && (
              <p className="mt-2 text-xs text-zinc-500 leading-4">{effort.hint}</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
