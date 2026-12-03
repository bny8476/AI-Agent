import { FormEvent, useState } from "react";
import "../SignIn/SignInPage.css";

interface SignUpPageProps {
  onSignUp: (user: { name: string; provider: string }) => void;
  onSwitchToSignIn: () => void;
}

export function SignUpPage({ onSignUp, onSwitchToSignIn }: SignUpPageProps) {
  const [email, setEmail] = useState("");

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    onSignUp({ name: email.trim(), provider: "email" });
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
          <h2>Create your account</h2>
          <p className="signin-subtitle">Enter your email to get started</p>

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
                <rect x="3" y="5" width="18" height="14" rx="2" />
                <path d="m3 7 9 6 9-6" />
              </svg>
              <input
                type="email"
                placeholder="Enter your email address"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoFocus
              />
            </div>

            <button type="submit" className="signup-continue-btn">
              Continue
            </button>
          </form>

          <button
            type="button"
            className="signin-email-toggle"
            style={{ marginTop: "1.25rem" }}
            onClick={onSwitchToSignIn}
          >
            Already have an account? Sign in
          </button>
        </div>
      </div>
    </div>
  );
}
