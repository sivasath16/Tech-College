import { Route, Routes } from 'react-router-dom'
import Navbar from './components/Navbar'
import ProtectedRoute, { RequireLogin } from './components/ProtectedRoute'
import Landing from './pages/Landing'
import Login from './pages/Login'
import RegisterStudent from './pages/RegisterStudent'
import RegisterRecruiter from './pages/RegisterRecruiter'
import StudentDashboard from './pages/StudentDashboard'
import RecruiterDashboard from './pages/RecruiterDashboard'
import AdminDashboard from './pages/AdminDashboard'
import ChangePassword from './pages/ChangePassword'
import Notifications from './pages/Notifications'

export default function App() {
  return (
    <>
      <Navbar />
      <main>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register/student" element={<RegisterStudent />} />
          <Route path="/register/recruiter" element={<RegisterRecruiter />} />
          <Route path="/student" element={<ProtectedRoute role="STUDENT"><StudentDashboard /></ProtectedRoute>} />
          <Route path="/recruiter" element={<ProtectedRoute role="RECRUITER"><RecruiterDashboard /></ProtectedRoute>} />
          <Route path="/admin" element={<ProtectedRoute role="ADMIN"><AdminDashboard /></ProtectedRoute>} />
          <Route path="/notifications" element={<RequireLogin><Notifications /></RequireLogin>} />
          <Route path="/account/password" element={<RequireLogin><ChangePassword /></RequireLogin>} />
          <Route path="*" element={<p className="center">Page not found.</p>} />
        </Routes>
      </main>
    </>
  )
}
