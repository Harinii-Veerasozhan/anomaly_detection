import React from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { Toaster } from "react-hot-toast";
import { useAuth } from "./auth.jsx";
import { LiveProvider } from "./live.jsx";
import Layout from "./components/Layout.jsx";
import Login from "./pages/Login.jsx";
import Signup from "./pages/Signup.jsx";
import Live from "./pages/Live.jsx";
import Alerts from "./pages/Alerts.jsx";
import Hosts from "./pages/Hosts.jsx";
import Warnings from "./pages/Warnings.jsx";
import AuthActivity from "./pages/AuthActivity.jsx";
import Remediation from "./pages/Remediation.jsx";
import Settings from "./pages/Settings.jsx";
import Profile from "./pages/Profile.jsx";
import Data from "./pages/Data.jsx";

const TOAST_STYLE = { style: { background: "#ffffff", color: "#0f172a", border: "1px solid #e3e8f0" } };

function OldHostLink() {
  const { hostId } = useParams();
  return <Navigate to={`/live/${hostId}`} replace />;
}

export default function App() {
  const { user, loading } = useAuth();

  if (loading) return <div className="center-page">Loading…</div>;

  if (!user) {
    return (
      <>
        <Toaster position="top-right" toastOptions={TOAST_STYLE} />
        <Routes>
          <Route path="/signup" element={<Signup />} />
          <Route path="*" element={<Login />} />
        </Routes>
      </>
    );
  }

  return (
    <LiveProvider>
      <Toaster position="top-right" toastOptions={TOAST_STYLE} />
      <Layout>
        <Routes>
          <Route path="/" element={<Live />} />
          <Route path="/live/:hostId" element={<Live />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/machines" element={<Hosts />} />
          <Route path="/data" element={<Data />} />
          <Route path="/hosts/:hostId" element={<OldHostLink />} />
          <Route path="/warnings" element={<Warnings />} />
          <Route path="/logins" element={<AuthActivity />} />
          <Route path="/response" element={<Remediation />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout>
    </LiveProvider>
  );
}
