import React, { useState } from "react";
import toast from "react-hot-toast";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Card } from "../components/ui.jsx";

export default function Profile() {
  const { user, refresh, isAdmin } = useAuth();
  const [form, setForm] = useState({ name: user.name, phone: user.phone || "", sms_enabled: user.sms_enabled });
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [perm, setPerm] = useState(typeof Notification !== "undefined" ? Notification.permission : "unsupported");

  const save = async (e) => {
    e.preventDefault();
    try {
      await api("/users/me", { method: "PUT", body: { ...form, phone: form.phone || null } });
      await refresh();
      toast.success("Profile saved");
    } catch (err) {
      toast.error(err.message);
    }
  };

  const changePw = async (e) => {
    e.preventDefault();
    try {
      await api("/users/me/password", { method: "PUT", body: pw });
      setPw({ current_password: "", new_password: "" });
      toast.success("Password changed");
    } catch (err) {
      toast.error(err.message);
    }
  };

  const enableNotifications = async () => {
    if (typeof Notification === "undefined") return;
    setPerm(await Notification.requestPermission());
  };

  return (
    <div className="page narrow">
      <h1>My Profile</h1>
      <Card title="Details and SMS alerts">
        <form className="form" onSubmit={save}>
          <label>Name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required minLength={2} /></label>
          <label>Email<input value={user.email} disabled /></label>
          <label>Phone (with country code)<input value={form.phone} placeholder="+919876543210" pattern="\+[0-9]{8,15}"
                 onChange={(e) => setForm({ ...form, phone: e.target.value })} /></label>
          <label className="check"><input type="checkbox" checked={form.sms_enabled}
                 onChange={(e) => setForm({ ...form, sms_enabled: e.target.checked })} /> Send me an SMS for every HIGH alert</label>
          {!isAdmin && <p className="tiny muted">SMS alerts are sent to admins only.</p>}
          <button className="btn btn-primary">Save</button>
        </form>
      </Card>
      <Card title="Browser notifications">
        <p className="small">Show a system notification for new alerts even when this tab is in the background.</p>
        {perm === "granted" ? <p className="text-ok">Enabled.</p> :
         perm === "denied" ? <p className="muted">Blocked in your browser settings.</p> :
         perm === "unsupported" ? <p className="muted">Not supported by this browser.</p> :
         <button className="btn" onClick={enableNotifications}>Enable browser notifications</button>}
      </Card>
      <Card title="Change password">
        <form className="form" onSubmit={changePw}>
          <label>Current password<input type="password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} required /></label>
          <label>New password (min 8)<input type="password" minLength={8} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} required /></label>
          <button className="btn">Change password</button>
        </form>
      </Card>
    </div>
  );
}
