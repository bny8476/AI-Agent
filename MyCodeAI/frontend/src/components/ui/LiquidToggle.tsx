import { useEffect, useMemo, useRef, useState } from "react";
import { animate, motion, useMotionValue, useSpring, useTransform, useVelocity } from "framer-motion";

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/* ══ 1 · Toggle ═══════════════════════════════════════════
   Two blobs, not one. The thumb crosses at once and a smaller
   drop follows it late, so for most of the crossing the pair
   is stretched into a single waisted capsule. They must stay
   OVERLAPPED — a goo bridge across a real gap comes out thin
   and reads as two blobs and a thread. */

const TRACK = 92;
/* ── the droplet, and the air round it ─────────────────────
   36 in a 46 track, so five pixels of track show all the way
   round. It was 40 with three, which is a thumb pressed into
   its slot; five is a droplet sitting in one.

   PAD is the same five, and it has to be: the inset at the
   ends and the inset above and below are the same gap seen
   twice, and at 40/4 they were 3 and 4 — near enough to look
   like a mistake rather than a decision.

   The size is handed to the stylesheet as `--liq-thumb`
   rather than written there as well. The travel maths needs
   it and so does the circle, and two copies of a number that
   must agree is one copy too many. */
const THUMB = 36;
const PAD = (46 - THUMB) / 2;

/* the two ends of the thumb's travel, and the line between */
const SHUT_X = PAD;
const OPEN_X = TRACK - THUMB - PAD;
const MID_X = (SHUT_X + OPEN_X) / 2;

export interface LiquidToggleProps {
  checked?: boolean;
  onChange?: (checked: boolean) => void;
  ariaLabel?: string;
  /* how much the droplet lengthens into its own travel, 0..100 */
  stretch?: number;
  /* how fast it crosses, 0..100 */
  speed?: number;
}

export function LiquidToggle({
  checked,
  onChange,
  ariaLabel = "Liquid toggle",
  stretch = 36,
  speed = 50,
}: LiquidToggleProps = {}) {
  const [internalOn, setInternalOn] = useState(Boolean(checked));
  const isControlled = checked !== undefined;
  const on = isControlled ? checked : internalOn;

  const setOn = (next: boolean | ((prev: boolean) => boolean)) => {
    const resolved = typeof next === "function" ? next(on) : next;
    if (!isControlled) setInternalOn(resolved);
    onChange?.(resolved);
  };

  /* held, so the settling spring knows to keep out of the way
     while a finger owns the thumb */
  const [held, setHeld] = useState(false);
  /* the pointer is over the switch. State and not `:hover`,
     because what it drives is a spring in the same transform
     the position lives in — see the note on `swell`. */
  const [hot, setHot] = useState(false);

  const rail = useRef<HTMLButtonElement | null>(null);
  const grip = useRef<{ id: number; grab: number | null; moved: boolean } | null>(null);

  const x = useMotionValue<number>(on ? OPEN_X : SHUT_X);

  /* ── ONE BODY. STRETCH, NOT A TRAIL. ─────────────────────
     Area is kept: scaleY is 1/scaleX, so the thumb is the same
     amount of droplet whatever it is doing. */
  const vel = useVelocity(x);
  const eased = useSpring(vel, { stiffness: 380, damping: 34, mass: 0.6 });
  const lengthen = (v: number) =>
    1 + Math.min(0.4, Math.abs(v) / 600) * (clamp(stretch, 0, 100) / 100);

  /* ── the hover swell goes in the SAME transform ────────── */
  const swell = useSpring(hot ? 1.035 : 1, {
    stiffness: 380,
    damping: 34,
    mass: 0.6,
  });
  const wide = useTransform([eased, swell], ([v, s]: number[]) => lengthen(v) * s);
  const tall = useTransform([eased, swell], ([v, s]: number[]) => s / lengthen(v));

  const settle = useMemo(
    () => ({
      type: "spring" as const,
      stiffness: 170 - (50 - speed) * 1.1,
      damping: 21.5,
      mass: 0.9,
    }),
    [speed],
  );

  useEffect(() => {
    if (held) return;
    const run = animate(x, on ? OPEN_X : SHUT_X, settle);
    return () => run.stop();
  }, [on, held, x, settle]);

  const local = (clientX: number) => {
    const el = rail.current;
    if (!el) return 0;
    const b = el.getBoundingClientRect();
    const k = b.width / (el.offsetWidth || b.width) || 1;
    return (clientX - b.left) / k;
  };

  const down = (e: React.PointerEvent) => {
    grip.current = { id: e.pointerId, grab: null, moved: false };
    setHeld(true);
    try { rail.current?.setPointerCapture(e.pointerId); } catch { /* not live */ }
  };

  const move = (e: React.PointerEvent) => {
    const g = grip.current;
    if (!g || g.id !== e.pointerId) return;
    const at = local(e.clientX);
    if (g.grab === null) g.grab = at - x.get();
    const next = clamp(at - g.grab, SHUT_X, OPEN_X);
    if (Math.abs(next - x.get()) > 0.4) g.moved = true;
    x.set(next);
    const past = next > MID_X;
    if (past !== on) { setOn(past); }
  };

  const up = (e: React.PointerEvent) => {
    const g = grip.current;
    if (!g) return;
    grip.current = null;
    try { rail.current?.releasePointerCapture?.(e.pointerId); } catch { /* never captured */ }
    if (!g.moved) { setOn((v) => !v); }
    setHeld(false);
  };

  return (
    <div className="liq-well" style={{ "--liq-thumb": `${THUMB}px` } as React.CSSProperties}>
      <button
        ref={rail}
        type="button"
        className="liq-sw"
        data-on={on}
        role="switch"
        aria-checked={on}
        aria-label={ariaLabel}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onPointerEnter={() => setHot(true)}
        onPointerLeave={() => setHot(false)}
        onKeyDown={(e) => {
          if (e.key !== " " && e.key !== "Enter") return;
          e.preventDefault();
          setOn((v) => !v);
        }}
      >
        <span className="liq-sw-blobs" aria-hidden="true">
          <motion.span className="liq-thumb" style={{ x, scaleX: wide, scaleY: tall }} />
        </span>
      </button>
    </div>
  );
}
