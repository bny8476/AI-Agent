import { FormEvent, useState } from "react";
import "../SignIn/SignInPage.css";

interface VerifyEmailPageProps {
  email: string;
  onVerified: (user: { name: string; provider: string }) => void;
  onBack: () => void;
}

export function VerifyEmailPage({ email, onVerified, onBack }: VerifyEmailPageProps) {
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!password.trim()) return;
    onVerified({ name: email, provider: "email" });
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

      <div className="signin-right">
        <div className="signin-card">
          <h2>Verify your email</h2>
          <p className="signin-subtitle">Enter the code we sent you</p>

          <form className="signup-form" onSubmit={handleSubmit}>
            <div className="signup-input-wrap">
              <svg
                className="signup-input-icon"
                viewBox="0 0 24 24"
                width="16"
                height="16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                aria-hidden="true"
              >
                <rect x="4" y="11" width="16" height="10" rx="2" />
                <path d="M8 11V7a4 4 0 0 1 8 0v4" />
              </svg>
              <input
                type={showPassword ? "text" : "password"}
                placeholder="Enter your Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                autoFocus
              />
              <button
                type="button"
                className="verify-eye-btn"
                onClick={() => setShowPassword((s) => !s)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                <svg
                  viewBox="0 0 24 24"
                  width="16"
                  height="16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  aria-hidden="true"
                >
                  <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              </button>
            </div>

            <button
              type="button"
              className="verify-forgot-link"
              onClick={onBack}
            >
              Forgot your password?
            </button>

            <button type="submit" className="signup-continue-btn">
              Continue
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
