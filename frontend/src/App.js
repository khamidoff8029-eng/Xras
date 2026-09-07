import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider, useAuth } from "./context/AuthContext";
import Layout from "./components/Layout";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Customers from "./pages/Customers";
import Branches from "./pages/Branches";
import Devices from "./pages/Devices";
import Music from "./pages/Music";
import Announcements from "./pages/Announcements";
import Scheduling from "./pages/Scheduling";
import Settings from "./pages/Settings";

function Protected({ children }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/giris" replace />;
  return children;
}

function AdminOnly({ children }) {
  const { user, isAdmin } = useAuth();
  if (!user) return <Navigate to="/giris" replace />;
  if (!isAdmin) return <Navigate to="/" replace />;
  return children;
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/giris" element={<Login />} />
      <Route
        element={
          <Protected>
            <Layout />
          </Protected>
        }
      >
        <Route path="/" element={<Dashboard />} />
        <Route path="/musteriler" element={<AdminOnly><Customers /></AdminOnly>} />
        <Route path="/subeler" element={<Branches />} />
        <Route path="/cihazlar" element={<Devices />} />
        <Route path="/muzik" element={<Music />} />
        <Route path="/anonslar" element={<Announcements />} />
        <Route path="/zamanlama" element={<Scheduling />} />
        <Route path="/ayarlar" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  return (
    <div className="App">
      <AuthProvider>
        <BrowserRouter>
          <AppRoutes />
          <Toaster position="top-right" richColors />
        </BrowserRouter>
      </AuthProvider>
    </div>
  );
}

export default App;
