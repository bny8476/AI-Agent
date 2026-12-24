import { FormEvent, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { setupAccount } from "../../services/auth";
import "../SignIn/SignInPage.css";

interface SignUpPageProps {
  onSignUp: (user: { name: string; provider: string }) => void;
  onSwitchToSignIn: () => void;
  setupTokenRequired?: boolean;
}

export function SignUpPage({
  onSignUp,
  onSwitchToSignIn,
  setupTokenRequired = false,
}: SignUpPageProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [setupToken, setSetupToken] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (loading) return;
    const username = email.trim();
    const hasNumber = /\d/.test(password);
    const hasSymbol = /[^A-Za-z0-9\s]/.test(password);
    if (!username || password.length < 6 || !hasNumber || !hasSymbol) {
      setError("Password must be at least 6 characters and include a number and a symbol.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await setupAccount({
        username,
        password,
        email: username,
        setupToken: setupTokenRequired ? setupToken : undefined,
      });
      onSignUp({ name: res.user.username, provider: "password" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setSetupToken("");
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
          <h2>Create your account</h2>
          <p className="signin-subtitle">Enter your email to get started</p>

          <form className="signup-form" onSubmit={handleSubmit}>
            {error && (
              <p className="text-[12.5px] text-red-500 mb-1">{error}</p>
            )}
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
                type="text"
                placeholder="Enter your username or email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="signup-input-wrap relative">
              <input
                type={showPassword ? "text" : "password"}
                placeholder="Password (min 6 chars, number & symbol)"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={6}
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
            {setupTokenRequired && (
              <input
                type="password"
                placeholder="Setup token"
                aria-label="Setup token"
                autoComplete="off"
                value={setupToken}
                onChange={(e) => setSetupToken(e.target.value)}
                required
              />
            )}
            <button type="submit" className="signup-continue-btn" disabled={loading}>
              {loading ? "Creating account..." : "Continue"}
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
