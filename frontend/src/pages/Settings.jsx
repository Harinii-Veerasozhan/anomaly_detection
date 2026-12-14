import React, { useEffect, useState } from "react";
import toast from "react-hot-toast";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Card, Empty } from "../components/ui.jsx";
import { fmtDateTime, usePoll } from "../util.js";

export default function Settings() {
  const { user } = useAuth();
  const settings = usePoll(() => api("/settings"), 0);
  const users = usePoll(() => api("/users"), 15000);
  const audit = usePoll(() => api("/audit"), 30000);
  const [values, setValues] = useState({});

  useEffect(() => {
    if (settings.data) setValues(Object.fromEntries(settings.data.map((s) => [s.name, s.value])));
  }, [settings.data]);

  const save = async (e) => {
    e.preventDefault();
    try {
      const body = { values: Object.fromEntries(Object.entries(values).map(([k, v]) => [k, Number(v)])) };
      await api("/settings", { method: "PUT", body });
      toast.success("Saved. The detector picks up new values within 30 seconds.");
      settings.reload();
    } catch (err) {
      toast.error(err.message);
    }
  };

  const userAction = async (id, path, body, method = "POST") => {
    try {
      await api(`/users/${id}${path}`, { method, body });
      users.reload();
    } catch (err) {
      toast.error(err.message);
    }
  };

  return (
    <div className="page">
      <h1>Settings</h1>
      <Card title="Rule thresholds and detector settings">
        {!settings.data ? <Empty>Loading…</Empty> : (
          <form onSubmit={save}>
            <table className="table">
              <thead><tr><th>Setting</th><th>Value</th><th>Meaning</th></tr></thead>
              <tbody>{settings.data.map((s) => (
                <tr key={s.name}>
                  <td><code>{s.name}</code></td>
                  <td><input type="number" step="any" min="0.01" className="num-input" value={values[s.name] ?? ""}
                             onChange={(e) => setValues({ ...values, [s.name]: e.target.value })} /></td>
                  <td className="muted small">{s.description}</td>
                </tr>
              ))}</tbody>
            </table>
            <button className="btn btn-primary">Save settings</button>
          </form>
        )}
      </Card>

      <Card title="Users">
        {!users.data ? <Empty>Loading…</Empty> : (
          <table className="table">
            <thead><tr><th>Name</th><th>Email</th><th>Phone</th><th>Role</th><th>SMS</th><th>Status</th><th>Last login</th><th>Actions</th></tr></thead>
            <tbody>{users.data.map((u) => (
              <tr key={u.id}>
                <td>{u.name}</td><td>{u.email}</td><td>{u.phone || "-"}</td><td>{u.role}</td>
                <td>{u.sms_enabled ? "on" : "off"}</td>
                <td>{u.approved ? "approved" : <b className="text-medium">waiting</b>}</td>
                <td className="nowrap">{fmtDateTime(u.last_login)}</td>
                <td className="nowrap">
                  {!u.approved && <button className="btn btn-small btn-primary" onClick={() => userAction(u.id, "/approve")}>Approve</button>}
                  {u.id !== user.id && (
                    <>
                      <button className="btn btn-small" onClick={() => userAction(u.id, "/role", { role: u.role === "admin" ? "viewer" : "admin" })}>
                        Make {u.role === "admin" ? "viewer" : "admin"}
                      </button>
                      <button className="btn btn-small btn-danger" onClick={() => window.confirm(`Delete ${u.email}?`) && userAction(u.id, "", undefined, "DELETE")}>Delete</button>
                    </>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>

      <Card title="Audit log">
        {!audit.data?.length ? <Empty>No entries.</Empty> : (
          <table className="table">
            <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Details</th><th>IP</th></tr></thead>
            <tbody>{audit.data.map((a) => (
              <tr key={a.id}><td className="nowrap">{fmtDateTime(a.ts)}</td><td>{a.user_name || "-"}</td><td>{a.action}</td><td className="explain">{a.details}</td><td>{a.ip || "-"}</td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
