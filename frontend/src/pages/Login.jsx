import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [signupConfig, setSignupConfig] = useState({ loading: true, allowed: false, error: "" });

  useEffect(() => {
    api("/auth/config")
      .then((config) => setSignupConfig({ loading: false, allowed: config.allow_signup, error: "" }))
      .catch((err) => setSignupConfig({ loading: false, allowed: false, error: err.message }));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err.message);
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
        {signupConfig.error && <p className="muted small">Sign-up settings could not be loaded: {signupConfig.error}</p>}
        <p className="muted tiny">Every login attempt here is monitored. Repeated wrong passwords raise an alert.</p>
      </form>
    </div>
  );
}
