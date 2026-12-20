import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/shell/AppShell";
import { SiteLayout } from "@/components/site/SiteLayout";
import { Spinner } from "@/components/ui/primitives";
import { AgentDashboard } from "@/features/agent/AgentDashboard";
import { AnalyticsPage } from "@/features/agent/AnalyticsPage";
import { CallsPage } from "@/features/agent/CallsPage";
import { DevModePage } from "@/features/agent/DevModePage";
import { IncidentsPage } from "@/features/agent/IncidentsPage";
import { KnowledgePage } from "@/features/agent/KnowledgePage";
import { LoginPage, homeFor } from "@/features/auth/LoginPage";
import { Community } from "@/features/site/Community";
import { Compiler } from "@/features/site/Compiler";
import { CourseDetail } from "@/features/site/CourseDetail";
import { Courses } from "@/features/site/Courses";
import { Dashboard } from "@/features/site/Dashboard";
import { Events } from "@/features/site/Events";
import { Home } from "@/features/site/Home";
import { InterviewPrep } from "@/features/site/InterviewPrep";
import { Jobs } from "@/features/site/Jobs";
import { LessonPlayer } from "@/features/site/LessonPlayer";
import { MockInterview } from "@/features/site/MockInterview";
import { MockTestRun } from "@/features/site/MockTestRun";
import { MockTests } from "@/features/site/MockTests";
import { Resume } from "@/features/site/Resume";
import { Roadmaps } from "@/features/site/Roadmaps";
import { Snappie } from "@/features/site/Snappie";
import { HistoryPage } from "@/features/student/HistoryPage";
import { AssistantPage } from "@/features/student/AssistantPage";
import { TicketsPage } from "@/features/TicketsPage";
import { CallOverlay } from "@/features/call/CallUI";
import { useAuth } from "@/lib/auth";

function Guard({ roles }: { roles: string[] }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-full grid place-items-center"><Spinner /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (!roles.includes(user.role)) return <Navigate to={homeFor(user.role)} replace />;
  return <AppShell />;
}

export default function App() {
  return (
    <>
    <CallOverlay />
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      {/* Public Techsnap-inspired demo website */}
      <Route element={<SiteLayout />}>
        <Route index element={<Home />} />
        <Route path="courses" element={<Courses />} />
        <Route path="courses/:code" element={<CourseDetail />} />
        <Route path="learn/:course/:lesson" element={<LessonPlayer />} />
        <Route path="roadmaps" element={<Roadmaps />} />
        <Route path="compiler" element={<Compiler />} />
        <Route path="mock-interview" element={<MockInterview />} />
        <Route path="interview-prep" element={<InterviewPrep />} />
        <Route path="mock-tests" element={<MockTests />} />
        <Route path="mock-tests/:code" element={<MockTestRun />} />
        <Route path="resume" element={<Resume />} />
        <Route path="snappie" element={<Snappie />} />
        <Route path="events" element={<Events />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="community" element={<Community />} />
        <Route path="dashboard" element={<Dashboard />} />
      </Route>
      {/* ResolveIQ student support (full page) */}
      <Route element={<Guard roles={["student"]} />}>
        <Route path="/student" element={<AssistantPage />} />
        <Route path="/student/history" element={<HistoryPage />} />
        <Route path="/student/tickets" element={<TicketsPage />} />
      </Route>
      {/* ResolveIQ human agent console */}
      <Route element={<Guard roles={["agent", "admin"]} />}>
        <Route path="/agent" element={<AgentDashboard />} />
        <Route path="/agent/tickets" element={<TicketsPage />} />
        <Route path="/agent/calls" element={<CallsPage />} />
        <Route path="/agent/incidents" element={<IncidentsPage />} />
        <Route path="/agent/knowledge" element={<KnowledgePage />} />
        <Route path="/agent/analytics" element={<AnalyticsPage />} />
        <Route path="/agent/dev" element={<DevModePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </>
  );
}
