import { ClipboardEvent, FormEvent, KeyboardEvent, useRef, useState } from "react";
import "../SignIn/SignInPage.css";

interface OtpVerifyPageProps {
  email: string;
  onVerified: (user: { name: string; provider: string }) => void;
  onBackToSignIn: () => void;
}

export function OtpVerifyPage({ email, onVerified, onBackToSignIn }: OtpVerifyPageProps) {
  const [digits, setDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const [resent, setResent] = useState(false);
  const inputRefs = useRef<Array<HTMLInputElement | null>>([]);

  function handleChange(index: number, value: string) {
    const clean = value.replace(/\D/g, "").slice(-1);
    const next = [...digits];
    next[index] = clean;
    setDigits(next);

    if (clean && index < 5) {
      inputRefs.current[index + 1]?.focus();
    }
  }

  function handleKeyDown(index: number, e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace" && !digits[index] && index > 0) {
      inputRefs.current[index - 1]?.focus();
    }
  }

  function handlePaste(e: ClipboardEvent<HTMLInputElement>) {
    e.preventDefault();
    const pasted = e.clipboardData.getData("text").replace(/\D/g, "").slice(0, 6);
    if (!pasted) return;
    const next = ["", "", "", "", "", ""];
    for (let i = 0; i < pasted.length; i += 1) {
      next[i] = pasted[i];
    }
    setDigits(next);
    const focusIdx = Math.min(pasted.length, 5);
    inputRefs.current[focusIdx]?.focus();
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (digits.some((d) => !d)) return;
    onVerified({ name: email || "User", provider: "email" });
  }

  return (
    <div className="signin-page">
      <div className="signin-left">
        <div className="signin-brand">
          <span className="signin-orb" aria-hidden="true" />
          <span className="signin-brand-name">MyAI</span>
        </div>

        <div className="signin-hero">
          <h1>
            Your AI workspace for
            <br />
            thinking,
            <br />
            building, and getting
            <br />
            things done.
          </h1>
          <p>Trusted by 50,000+ teams worldwide.</p>
        </div>
      </div>

      <div className="signin-right otp-right-col">
        <button type="button" className="otp-back-btn" onClick={onBackToSignIn}>
          ← Back to sign in
        </button>

        <div className="signin-card">
          <h2>Check your email</h2>
          <p className="signin-subtitle">
            We sent a 6-digit code to {email || "you@example.com"}
          </p>

          <form className="signup-form" onSubmit={handleSubmit}>
            <div className="otp-grid">
              {digits.map((digit, idx) => (
                <input
                  key={idx}
                  ref={(el) => {
                    inputRefs.current[idx] = el;
                  }}
                  type="text"
                  inputMode="numeric"
                  maxLength={1}
                  className="otp-box"
                  value={digit}
                  onChange={(e) => handleChange(idx, e.target.value)}
                  onKeyDown={(e) => handleKeyDown(idx, e)}
                  onPaste={handlePaste}
                  autoFocus={idx === 0}
                  aria-label={`Digit ${idx + 1}`}
                />
              ))}
            </div>

            <button
              type="submit"
              className="signup-continue-btn"
              disabled={digits.some((d) => !d)}
            >
              Verify &amp; continue
            </button>
          </form>

          <div className="otp-resend-row">
            <span>Didn&apos;t receive the code?</span>{" "}
            <button
              type="button"
              className="verify-forgot-link"
              onClick={() => setResent(true)}
            >
              {resent ? "Sent!" : "Resend"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
