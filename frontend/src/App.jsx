import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "react-hot-toast";
import { useAuth } from "./auth.jsx";
import { LiveProvider } from "./live.jsx";
import Layout from "./components/Layout.jsx";
import Login from "./pages/Login.jsx";
import Signup from "./pages/Signup.jsx";
import Overview from "./pages/Overview.jsx";
import Alerts from "./pages/Alerts.jsx";
import Hosts from "./pages/Hosts.jsx";
import HostDetail from "./pages/HostDetail.jsx";
import Warnings from "./pages/Warnings.jsx";
import AuthActivity from "./pages/AuthActivity.jsx";
import Remediation from "./pages/Remediation.jsx";
import Settings from "./pages/Settings.jsx";
import Profile from "./pages/Profile.jsx";

export default function App() {
  const { user, loading, isAdmin } = useAuth();

  if (loading) return <div className="center-page">Loading…</div>;

  if (!user) {
    return (
      <>
        <Toaster position="top-right" />
        <Routes>
          <Route path="/signup" element={<Signup />} />
          <Route path="*" element={<Login />} />
        </Routes>
      </>
    );
  }

  return (
    <LiveProvider>
      <Toaster position="top-right" />
      <Layout>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/hosts" element={<Hosts />} />
          <Route path="/hosts/:hostId" element={<HostDetail />} />
          <Route path="/warnings" element={<Warnings />} />
          <Route path="/auth" element={<AuthActivity />} />
          <Route path="/remediation" element={<Remediation />} />
          <Route path="/settings" element={isAdmin ? <Settings /> : <Navigate to="/" />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout>
    </LiveProvider>
  );
}
