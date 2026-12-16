import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";

const SERVER_UNREACHABLE = "Cannot reach the server — start it with bash run.sh";
const isNetworkError = (error) => error instanceof TypeError
  || /failed to fetch|networkerror|load failed/i.test(error?.message || "");

export default function Signup() {
  const [form, setForm] = useState({ name: "", email: "", phone: "", password: "", sms_enabled: false });
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [signupAllowed, setSignupAllowed] = useState(null);
  const [configError, setConfigError] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  useEffect(() => {
    api("/auth/config")
      .then((config) => setSignupAllowed(config.allow_signup))
      .catch((err) => setConfigError(err.message));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await api("/auth/signup", { method: "POST", body: { ...form, phone: form.phone || null } });
      setDone(res.message);
    } catch (err) {
      setError(isNetworkError(err) ? SERVER_UNREACHABLE : err.message);
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div className="auth-page">
        <div className="auth-card">
          <h2>Account created</h2>
          <p>{done}</p>
          <Link className="btn btn-primary wide" to="/">Back to login</Link>
        </div>
      </div>
    );
  }

  if (signupAllowed === false) {
    return (
      <div className="auth-page">
        <div className="auth-card">
          <h2>Sign-up is disabled</h2>
          <p>New accounts cannot be created right now.</p>
          <Link className="btn btn-primary wide" to="/">Back to login</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <h2>Create an account</h2>
        <label>Full name<input value={form.name} onChange={set("name")} required minLength={2} /></label>
        <label>Email<input type="email" value={form.email} onChange={set("email")} required /></label>
        <label>Phone for SMS alerts (with country code)
          <input value={form.phone} onChange={set("phone")} placeholder="+919876543210" pattern="\+[0-9]{8,15}" />
        </label>
        <label>Password (min 4 characters)<input type="password" value={form.password} onChange={set("password")} required minLength={4} /></label>
        <label className="check"><input type="checkbox" checked={form.sms_enabled} onChange={set("sms_enabled")} /> Send me SMS for HIGH alerts</label>
        {configError && <div className="error-note">Could not load sign-up settings: {configError}</div>}
        {error && <div className="error-note">{error}</div>}
        <button className="btn btn-primary wide" disabled={busy}>{busy ? "Creating…" : "Sign up"}</button>
        <p className="muted small">Already have an account? <Link to="/">Log in</Link></p>
      </form>
    </div>
  );
}
