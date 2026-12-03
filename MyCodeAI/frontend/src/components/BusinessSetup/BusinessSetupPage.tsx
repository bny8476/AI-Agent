import { FormEvent, useState } from "react";
import "../SignIn/SignInPage.css";

const JOB_TITLES = [
  "Developer",
  "Copywriter",
  "Consultant",
  "Photographer",
  "Designer",
  "Other",
];

interface BusinessSetupPageProps {
  email: string;
  onComplete: (user: { name: string; provider: string; jobTitle?: string }) => void;
  onBackToSignIn: () => void;
}

export function BusinessSetupPage({
  email,
  onComplete,
  onBackToSignIn,
}: BusinessSetupPageProps) {
  const [selectedRole, setSelectedRole] = useState<string>("Developer");

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    onComplete({
      name: email || "User",
      provider: "email",
      jobTitle: selectedRole,
    });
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
          <h2>Set up your profile</h2>
          <p className="setup-label">What&apos;s your job title?</p>

          <form className="signup-form" onSubmit={handleSubmit}>
            <div className="setup-grid">
              {JOB_TITLES.map((title) => (
                <button
                  key={title}
                  type="button"
                  className={
                    selectedRole === title ? "setup-pill setup-pill-active" : "setup-pill"
                  }
                  onClick={() => setSelectedRole(title)}
                >
                  {title}
                </button>
              ))}
            </div>

            <button type="submit" className="signup-continue-btn">
              Get started
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
