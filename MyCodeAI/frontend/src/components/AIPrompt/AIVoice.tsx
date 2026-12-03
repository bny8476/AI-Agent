import { useEffect, useRef, useState } from "react";

type Mode = "idle" | "recording" | "review";

const BAR_COUNT = 48;
const BAR_IDS = Array.from({ length: BAR_COUNT }, (_, i) => `bar-${i}`);
const REST_LEVEL = 0.14;

const formatTime = (seconds: number) => {
  const whole = Math.floor(seconds);
  const mins = Math.floor(whole / 60);
  const secs = whole % 60;
  return `${mins.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
};

interface AIVoiceProps {
  onSend: (durationSeconds: number) => void;
  onClose: () => void;
}

export function AIVoice({ onSend, onClose }: AIVoiceProps) {
  const [mode, setMode] = useState<Mode>("idle");
  const [seconds, setSeconds] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const [bars, setBars] = useState<number[]>(() => BAR_IDS.map(() => REST_LEVEL));

  const streamRef = useRef<MediaStream | null>(null);
  const startedAtRef = useRef(0);

  useEffect(() => {
    void startRecording();
    return () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  useEffect(() => {
    if (mode !== "recording") return;
    setSeconds(0);
    startedAtRef.current = Date.now();
    const timer = setInterval(() => {
      setSeconds(Math.floor((Date.now() - startedAtRef.current) / 1000));
    }, 250);
    const wave = setInterval(() => {
      setBars((prev) => {
        const next = prev.slice(1);
        next.push(0.2 + Math.random() * 0.78);
        return next;
      });
    }, 80);
    return () => {
      clearInterval(timer);
      clearInterval(wave);
    };
  }, [mode]);

  async function startRecording() {
    setPermissionDenied(false);
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        setPermissionDenied(true);
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      setPlaying(false);
      setMode("recording");
    } catch {
      setPermissionDenied(true);
    }
  }

  function stopRecording() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    const taken = Math.max(1, (Date.now() - startedAtRef.current) / 1000);
    setDuration(taken);
    setMode("review");
  }

  function handleMainClick() {
    if (mode === "recording") {
      stopRecording();
    } else if (mode === "review") {
      setPlaying((p) => !p);
    } else {
      void startRecording();
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-[3px] p-4"
      onClick={onClose}
    >
      <div
        data-name="ModelSelector/Popover"
        onClick={(e) => e.stopPropagation()}
        className="relative w-full max-w-[380px] rounded-[24px] bg-white p-6 shadow-2xl ring-1 ring-black/10"
      >
        <button
          type="button"
          aria-label="Close voice mode"
          onClick={onClose}
          className="absolute right-4 top-4 text-sm text-[#8a8a8a] hover:text-[#0d0d0d] cursor-pointer"
        >
          ✕
        </button>

        {permissionDenied ? (
          <div className="py-2">
            <h3 className="text-[16px] font-semibold text-[#0d0d0d] mb-3">
              Microphone access required
            </h3>
            <div className="h-px bg-[#ececef] mb-3" />
            <p className="text-[13px] text-[#525252] leading-relaxed">
              To use voice mode, you&apos;ll need to enable your microphone and try again.
            </p>
            <div className="mt-4 flex justify-end">
              <button
                type="button"
                onClick={() => void startRecording()}
                className="rounded-full bg-[#0d0d0f] px-4 py-1.5 text-xs font-medium text-white cursor-pointer"
              >
                Try again
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 pt-2">
            <button
              type="button"
              onClick={handleMainClick}
              aria-label={
                mode === "recording"
                  ? "Stop recording"
                  : mode === "review"
                  ? playing
                    ? "Pause playback"
                    : "Play recording"
                  : "Start recording"
              }
              className={`flex size-16 items-center justify-center rounded-full transition-colors cursor-pointer ${
                mode === "recording"
                  ? "bg-red-500/15 ring-2 ring-red-500/40"
                  : "bg-black/5 hover:bg-black/10 ring-1 ring-black/10"
              }`}
            >
              {mode === "recording" ? (
                <span className="size-5 rounded-[6px] bg-red-500" />
              ) : mode === "review" ? (
                <span className="text-lg font-bold text-[#0d0d0d]">
                  {playing ? "❚❚" : "▶"}
                </span>
              ) : (
                <svg
                  viewBox="0 0 24 24"
                  width="24"
                  height="24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="text-[#0d0d0d]"
                >
                  <rect x="9" y="2" width="6" height="11" rx="3" />
                  <path d="M5 10a7 7 0 0 0 14 0" />
                  <path d="M12 17v5" />
                </svg>
              )}
            </button>

            <div className="flex items-center gap-2 font-mono text-sm tabular-nums text-[#525252]">
              {mode === "recording" && (
                <span className="size-2 rounded-full bg-red-500 animate-pulse" />
              )}
              <span>{formatTime(mode === "review" ? duration : seconds)}</span>
            </div>

            <div className="flex h-8 w-60 items-center justify-center gap-[2px] overflow-hidden">
              {bars.map((lvl, i) => (
                <span
                  key={BAR_IDS[i]}
                  className={`h-full w-[3px] shrink-0 rounded-full transition-transform duration-100 ${
                    mode === "recording" ? "bg-[#0d0d0d]/70" : "bg-[#0d0d0d]/20"
                  }`}
                  style={{ transform: `scaleY(${lvl.toFixed(2)})` }}
                />
              ))}
            </div>

            {mode === "review" ? (
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => {
                    setPlaying(false);
                    setMode("idle");
                    setBars(BAR_IDS.map(() => REST_LEVEL));
                  }}
                  className="rounded-full px-3 py-1.5 text-xs font-medium text-[#525252] hover:bg-black/5 cursor-pointer"
                >
                  ✕ Discard
                </button>
                <button
                  type="button"
                  onClick={() => {
                    onSend(duration);
                    onClose();
                  }}
                  className="rounded-full bg-[#0d0d0f] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#262626] cursor-pointer"
                >
                  Send ↑
                </button>
              </div>
            ) : (
              <span className="text-xs text-[#8a8a8a]">
                {mode === "recording" ? "Listening..." : "Click to speak"}
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
