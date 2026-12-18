import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./lib/auth";
import { ToastProvider } from "./components/feedback";
import Shell from "./components/Shell";
import SignIn from "./pages/SignIn";
import Overview from "./pages/Overview";
import Queue from "./pages/Queue";
import Patients from "./pages/Patients";
import PatientDetail from "./pages/PatientDetail";
import Assistant from "./pages/Assistant";
import Records from "./pages/Records";
import Directory from "./pages/Directory";

/**
 * The route table differs by role, and the index route differs most: a
 * patient lands on their own record, a clinician lands on a working queue.
 *
 * Routes a role has no business on are not registered at all, so a typed URL
 * falls through to the catch-all and goes home. That is a convenience, not a
 * control — `/api/patients/` answers 404 to a patient regardless of what the
 * client does.
 */
function Routed() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100vh",
                    color: "var(--ink-faint)", fontSize: 13 }}>
        Loading your session...
      </div>
    );
  }

  if (!user) return <SignIn />;

  const clinician = user.role === "doctor" || user.role === "admin";

  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={clinician ? <Queue /> : <Overview />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="directory" element={<Directory />} />
        {clinician ? (
          <>
            <Route path="patients" element={<Patients />} />
            <Route path="patients/:id" element={<PatientDetail />} />
          </>
        ) : (
          <Route path="records" element={<Records />} />
        )}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider><Routed /></AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}
