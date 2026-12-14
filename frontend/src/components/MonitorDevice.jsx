import React, { useEffect, useState } from "react";
import toast from "react-hot-toast";
import { api } from "../api.js";

function detectOS() {
  const ua = navigator.userAgent || "";
  if (/Windows/i.test(ua)) return "windows";
  if (/Mac OS X|Macintosh/i.test(ua) && !/iPhone|iPad/i.test(ua)) return "mac";
  if (/Linux/i.test(ua) && !/Android/i.test(ua)) return "linux";
  return "other";
}

const DEFAULT_NAME = { windows: "my-windows-pc", mac: "my-mac", linux: "my-linux-pc", other: "my-device" };

function commands(os, origin, key) {
  if (os === "windows") {
    return [
      "# PowerShell (Run as Administrator so login events can be read)",
      "mkdir $HOME\\anomaly-agent -Force; cd $HOME\\anomaly-agent",
      `Invoke-WebRequest ${origin}/api/agent/agent.py -OutFile agent.py`,
      "python -m pip install psutil requests",
      `python agent.py --server ${origin} --api-key ${key}`,
    ].join("\n");
  }
  return [
    `# Terminal${os === "linux" ? " (sudo lets the agent read /var/log/auth.log)" : ""}`,
    "mkdir -p ~/anomaly-agent && cd ~/anomaly-agent",
    `curl -fsSLO ${origin}/api/agent/agent.py`,
    "python3 -m pip install --user psutil requests",
    `${os === "linux" ? "sudo " : ""}python3 agent.py --server ${origin} --api-key ${key}`,
  ].join("\n");
}

/** Adds the machine the user is browsing from and waits until its agent starts streaming. */
export default function MonitorDevice({ onClose, onConnected }) {
  const [os, setOs] = useState(detectOS());
  const [name, setName] = useState(DEFAULT_NAME[detectOS()]);
  const [info, setInfo] = useState(null);
  const [busy, setBusy] = useState(false);
  const origin = window.location.origin;
  const inCodespaces = window.location.hostname.endsWith(".app.github.dev");

  const create = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      setInfo(await api("/hosts", { method: "POST", body: { host_id: name.trim().toLowerCase() } }));
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };

  // Once the key exists, watch for the first reading from that machine.
  useEffect(() => {
    if (!info) return undefined;
    const id = setInterval(async () => {
      try {
        const hosts = await api("/hosts");
        const h = hosts.find((x) => x.host_id === info.host_id);
        if (h && h.online) {
          clearInterval(id);
          toast.success(`${info.host_id} is connected and streaming live data`);
          onConnected(info.host_id);
        }
      } catch {
        /* keep waiting */
      }
    }, 3000);
    return () => clearInterval(id);
  }, [info, onConnected]);

  const text = info ? commands(os, origin, info.api_key) : "";
  const copy = () => navigator.clipboard?.writeText(text.split("\n").filter((l) => !l.startsWith("#")).join("\n"))
    .then(() => toast.success("Commands copied"));

  return (
    <div className="modal-back">
      <div className="modal">
        <h2>Monitor this device</h2>
        {!info ? (
          <form className="form" style={{ width: "100%" }} onSubmit={create}>
            <p className="muted small">
              The dashboard cannot read your computer by itself. A small agent (2 packages, under 100 MB) runs on the
              machine and streams its real CPU, memory, disk, network, processes and logins here every 2 seconds.
            </p>
            <label>Name for this machine
              <input value={name} onChange={(e) => setName(e.target.value)} pattern="[a-z0-9][a-z0-9_\-]{2,39}"
                     title="3-40 lowercase letters, digits, - or _" required />
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" disabled={busy}>{busy ? "Creating…" : "Create and show the command"}</button>
              <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
            </div>
          </form>
        ) : (
          <>
            <p className="small">Run this on <b>{info.host_id}</b>. The key is shown only once.</p>
            <div className="tabs os-tabs">
              {["windows", "mac", "linux"].map((o) => (
                <button key={o} className={os === o ? "tab active" : "tab"} onClick={() => setOs(o)}>
                  {o === "windows" ? "Windows" : o === "mac" ? "macOS" : "Linux"}
                </button>
              ))}
            </div>
            <code className="codebox">{text}</code>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" onClick={copy}>Copy commands</button>
              <button className="btn btn-ghost" onClick={onClose}>Close</button>
            </div>
            {inCodespaces && (
              <p className="error-note small">
                Codespaces: first open the Ports tab, right-click port 3000 → Port Visibility → <b>Public</b>, or the
                laptop cannot reach this address.
              </p>
            )}
            <p className="muted small"><span className="dot dot-on" /> Waiting for the first reading from {info.host_id}…</p>
          </>
        )}
      </div>
    </div>
  );
}
