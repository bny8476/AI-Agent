import { FormEvent, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { login } from "../../services/auth";
import "./SignInPage.css";

interface SignInPageProps {
  onSignIn: (user: { name: string; provider: string }) => void;
  onSwitchToSignUp?: () => void;
}

export function SignInPage({ onSignIn, onSwitchToSignUp }: SignInPageProps) {
  const [showEmailForm, setShowEmailForm] = useState(true);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleEmailSubmit(e: FormEvent) {
    e.preventDefault();
    if (loading) return;
    const username = email.trim();
    if (!username || !password) {
      setError("Username/email and password are required.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await login({ username, password });
      onSignIn({ name: res.user.username, provider: "password" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid username or password.");
    } finally {
      setLoading(false);
    }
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
          <h2>Welcome back</h2>
          <p className="signin-subtitle">Sign in to continue to MyAI</p>

          <div className="signin-oauth-list">
            <button
              type="button"
              className="signin-oauth-btn"
              onClick={() =>
                window.open(
                  `https://accounts.google.com/o/oauth2/v2/auth?response_type=code&scope=openid%20email%20profile&redirect_uri=${encodeURIComponent(window.location.origin)}`,
                  "_blank",
                  "noopener,noreferrer"
                )
              }
            >
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                <path
                  fill="#4285F4"
                  d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
                />
                <path
                  fill="#34A853"
                  d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24Z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14Z"
                />
                <path
                  fill="#EA4335"
                  d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96Z"
                />
              </svg>
              <span>Continue with Google</span>
            </button>

            <button
              type="button"
              className="signin-oauth-btn"
              onClick={() =>
                window.open(
                  "https://github.com/login/oauth/authorize?scope=read:user%20user:email",
                  "_blank",
                  "noopener,noreferrer"
                )
              }
            >
              <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12Z" />
              </svg>
              <span>Continue with GitHub</span>
            </button>

            <button
              type="button"
              className="signin-oauth-btn"
              onClick={() =>
                window.open(
                  `https://appleid.apple.com/auth/authorize?response_type=code&scope=name%20email&redirect_uri=${encodeURIComponent(window.location.origin)}`,
                  "_blank",
                  "noopener,noreferrer"
                )
              }
            >
              <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                <path d="M17.05 20.28c-.98.95-2.05.8-3.08.35-1.09-.46-2.09-.48-3.24 0-1.44.62-2.2.44-3.06-.35C2.79 15.25 3.51 7.59 9.05 7.31c1.35.07 2.29.74 3.08.8 1.18-.24 2.31-.93 3.57-.84 1.51.12 2.65.72 3.4 1.8-3.12 1.87-2.38 5.98.48 7.13-.57 1.5-1.31 2.99-2.54 4.09l.01-.01ZM12.03 7.25c-.15-2.23 1.66-4.07 3.74-4.25.29 2.58-2.34 4.5-3.74 4.25Z" />
              </svg>
              <span>Continue with Apple</span>
            </button>
          </div>

          <div className="signin-divider">
            <span>or</span>
          </div>

          {!showEmailForm ? (
            <button
              type="button"
              className="signin-email-toggle"
              onClick={() => setShowEmailForm(true)}
            >
              Continue with email
            </button>
          ) : (
            <form className="signin-email-form" onSubmit={handleEmailSubmit}>
              {error && (
                <p className="text-[12.5px] text-red-500 mb-1">{error}</p>
              )}
              <input
                type="text"
                placeholder="Username or email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoFocus
              />
              <div className="relative w-full">
                <input
                  type={showPassword ? "text" : "password"}
                  placeholder="Password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full pr-10"
                  required
                />
                <button
                  type="button"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[#9ca3af] hover:text-white transition-colors cursor-pointer"
                >
                  {showPassword ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              <button type="submit" className="signin-email-submit">
                Sign in
              </button>
            </form>
          )}

          {onSwitchToSignUp && (
            <button
              type="button"
              className="signin-email-toggle"
              style={{ marginTop: "1rem" }}
              onClick={onSwitchToSignUp}
            >
              Don&apos;t have an account? Sign up
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
