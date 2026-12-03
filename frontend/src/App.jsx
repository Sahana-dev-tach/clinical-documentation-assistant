import { useEffect, useState } from "react";

import Header from "./components/Header.jsx";
import Sidebar from "./components/Sidebar.jsx";
import { LoadingState } from "./components/ui.jsx";
import ConsultationPage from "./pages/ConsultationPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import FollowUpPage from "./pages/FollowUpPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import PendingFollowUpsPage from "./pages/PendingFollowUpsPage.jsx";
import { getCurrentUser, logout, setUnauthorizedHandler } from "./services/api.js";
import "./App.css";

const TITLES = {
  dashboard: "Doctor dashboard",
  consultation: "Consultation workspace",
  "follow-up": "Follow-up request",
  "pending-follow-ups": "Pending follow-ups",
};

// Pages that work without a selected consultation.
const STANDALONE_PAGES = new Set(["dashboard", "pending-follow-ups"]);

function App() {
  // Sign-in state: "checking" (asking the backend), "signed_out", or "signed_in".
  const [auth, setAuth] = useState({ status: "checking", user: null, notice: null });
  const [page, setPage] = useState("dashboard");
  const [consultation, setConsultation] = useState(null);
  // The transcript lives in memory only (never in browser storage) and is shared by the
  // note and follow-up screens of the selected consultation.
  const [transcript, setTranscript] = useState("");

  function showLogin(notice = null) {
    // Forget everything clinical from the previous session.
    setConsultation(null);
    setTranscript("");
    setPage("dashboard");
    setAuth({ status: "signed_out", user: null, notice });
  }

  useEffect(() => {
    setUnauthorizedHandler(() => showLogin("Your session has ended. Please sign in again."));
    getCurrentUser()
      .then((user) => setAuth({ status: "signed_in", user, notice: null }))
      .catch(() => showLogin());
    return () => setUnauthorizedHandler(null);
  }, []);

  async function signOut() {
    try {
      await logout();
    } finally {
      sessionStorage.clear(); // paused-workflow thread ids belong to the old session
      showLogin("You have signed out.");
    }
  }

  if (auth.status === "checking") {
    return (
      <main className="login">
        <LoadingState title="Checking your sign-in..." />
      </main>
    );
  }
  if (auth.status === "signed_out") {
    return (
      <LoginPage
        notice={auth.notice}
        onSignedIn={(user) => {
          setPage("dashboard");
          setAuth({ status: "signed_in", user, notice: null });
        }}
      />
    );
  }

  function openConsultation(selected) {
    if (selected.consultation_id !== consultation?.consultation_id) setTranscript("");
    setConsultation(selected);
    setPage("consultation");
  }

  const current = consultation || STANDALONE_PAGES.has(page) ? page : "dashboard";

  return (
    <div className="layout">
      <Sidebar currentPage={current} onNavigate={setPage} consultation={consultation} />
      <div className="layout__main">
        <Header title={TITLES[current]} user={auth.user} onSignOut={signOut} />
        <main className="content">
          {current === "dashboard" && (
            <DashboardPage
              onOpenConsultation={openConsultation}
              onOpenPendingFollowUps={() => setPage("pending-follow-ups")}
            />
          )}
          {current === "pending-follow-ups" && (
            <PendingFollowUpsPage onBack={() => setPage("dashboard")} onOpenConsultation={openConsultation} />
          )}
          {current === "consultation" && (
            <ConsultationPage
              key={consultation.consultation_id}
              consultation={consultation}
              transcript={transcript}
              onTranscriptChange={setTranscript}
              onCreateFollowUp={() => setPage("follow-up")}
            />
          )}
          {current === "follow-up" && (
            <FollowUpPage
              key={consultation.consultation_id}
              consultation={consultation}
              transcript={transcript}
              onTranscriptChange={setTranscript}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
