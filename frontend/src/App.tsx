import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./lib/auth";
import Shell from "./components/Shell";
import SignIn from "./pages/SignIn";
import Overview from "./pages/Overview";
import Assistant from "./pages/Assistant";
import Records from "./pages/Records";
import Directory from "./pages/Directory";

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

  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<Overview />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="records" element={<Records />} />
        <Route path="directory" element={<Directory />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider><Routed /></AuthProvider>
    </BrowserRouter>
  );
}
