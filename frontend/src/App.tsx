import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import Shell from './components/Shell';
import { AuthProvider, RedirectIfAuthed, RequireAuth } from './lib/auth';
import { AccountPage, ApiKeyPage, ProfilePage, ProjectsPage } from './pages/Account';
import {
  AdminActivity, AdminAgents, AdminOverview, AdminRegistrations, AdminSettings, AdminUsage, AdminUserDetailPage, AdminUsers,
} from './pages/admin/Admin';
import { Landing, Login, NotFound, Register, VerifyEmail } from './pages/Public';
import Workspace from './pages/Workspace';

const page = (el: React.ReactNode, opts: { admin?: boolean; allowPending?: boolean } = {}) => (
  <RequireAuth {...opts}><Shell>{el}</Shell></RequireAuth>
);

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<RedirectIfAuthed><Login /></RedirectIfAuthed>} />
          <Route path="/register" element={<RedirectIfAuthed><Register /></RedirectIfAuthed>} />
          <Route path="/verify-email" element={<VerifyEmail />} />

          <Route path="/app" element={<RequireAuth><Workspace /></RequireAuth>} />
          <Route path="/projects" element={page(<ProjectsPage />)} />
          <Route path="/profile" element={page(<ProfilePage />)} />
          <Route path="/settings/api-key" element={page(<ApiKeyPage />)} />
          <Route path="/account" element={page(<AccountPage />)} />
          <Route path="/account/password" element={page(<AccountPage />)} />

          <Route path="/admin" element={page(<AdminOverview />, { admin: true })} />
          <Route path="/admin/registrations" element={page(<AdminRegistrations />, { admin: true })} />
          <Route path="/admin/users" element={page(<AdminUsers />, { admin: true })} />
          <Route path="/admin/users/:id" element={page(<AdminUserDetailPage />, { admin: true })} />
          <Route path="/admin/usage" element={page(<AdminUsage />, { admin: true })} />
          <Route path="/admin/agents" element={page(<AdminAgents />, { admin: true })} />
          <Route path="/admin/activity" element={page(<AdminActivity />, { admin: true })} />
          <Route path="/admin/settings" element={page(<AdminSettings />, { admin: true })} />

          <Route path="/settings" element={<Navigate to="/settings/api-key" replace />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
