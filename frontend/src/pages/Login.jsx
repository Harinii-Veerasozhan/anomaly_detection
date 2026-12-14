import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth.jsx";

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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
        <p className="muted small">No account? <Link to="/signup">Sign up</Link> (an admin approves new accounts).</p>
        <p className="muted tiny">Every login attempt here is monitored. Repeated wrong passwords raise an alert.</p>
      </form>
    </div>
  );
}
