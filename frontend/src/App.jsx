import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "react-hot-toast";
import { useAuth } from "./auth.jsx";
import { LiveProvider } from "./live.jsx";
import Layout from "./components/Layout.jsx";
import Login from "./pages/Login.jsx";
import Signup from "./pages/Signup.jsx";
import Dashboard from "./dashboard/Dashboard.jsx";
import Alerts from "./pages/Alerts.jsx";
import Settings from "./pages/Settings.jsx";
import Data from "./pages/Data.jsx";

const TOAST_STYLE = { style: { background: "#ffffff", color: "#0f172a", border: "1px solid #e3e8f0" } };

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
          <Route path="/" element={<Dashboard />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/reports" element={<Data />} />
          <Route path="/data" element={<Navigate to="/reports" replace />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout>
    </LiveProvider>
  );
}
