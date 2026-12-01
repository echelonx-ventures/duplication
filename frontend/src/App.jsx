import { HashRouter, Routes, Route, Navigate } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import Login from './pages/Login';
import Settings from './pages/Settings';
import Cloud from './pages/Cloud';

function requireAuth() {
  return !!localStorage.getItem('token');
}

function App() {
  return (
    <HashRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/"
          element={requireAuth() ? <Dashboard /> : <Navigate to="/login" replace />}
        />
        <Route
          path="/settings"
          element={requireAuth() ? <Settings /> : <Navigate to="/login" replace />}
        />
        <Route
          path="/cloud"
          element={requireAuth() ? <Cloud /> : <Navigate to="/login" replace />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </HashRouter>
  );
}

export default App;
