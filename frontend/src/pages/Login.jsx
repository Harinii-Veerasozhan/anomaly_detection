import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";

const SERVER_UNREACHABLE = "Cannot reach the server — start it with bash run.sh";
const isNetworkError = (error) => error instanceof TypeError
  || /failed to fetch|networkerror|load failed/i.test(error?.message || "");

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [signupConfig, setSignupConfig] = useState({ loading: true, allowed: true, error: "" });

  useEffect(() => {
    api("/auth/config")
      .then((config) => setSignupConfig({ loading: false, allowed: config.allow_signup !== false, error: "" }))
      .catch((err) => setSignupConfig({
        loading: false,
        allowed: true,
        error: isNetworkError(err) ? SERVER_UNREACHABLE : `Sign-up settings could not be loaded: ${err.message}`,
      }));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(isNetworkError(err) ? SERVER_UNREACHABLE : err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand big"><span className="brand-dot" /> Anomaly Monitor</div>
        <p className="muted">Real-time anomaly detection in IT system logs</p>
        <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
        {error && <div className="error-note">{error}</div>}
        <button className="btn btn-primary wide" disabled={busy}>{busy ? "Logging in…" : "Log in"}</button>
        {signupConfig.allowed && <p className="muted small">No account? <Link to="/signup">Sign up</Link>.</p>}
        {signupConfig.error && signupConfig.error !== error && <div className="error-note">{signupConfig.error}</div>}
        <p className="muted tiny">Every login attempt here is monitored. Repeated wrong passwords raise an alert.</p>
      </form>
    </div>
  );
}
