import { ChevronRight, LogOut, RefreshCw, UserRound, Wifi, WifiOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { getHealth } from "../services/api.js";
import { IconButton } from "./ui.jsx";

// Backend connection status from GET /api/health, with a retry when it fails.
export function useBackendStatus() {
  const [state, setState] = useState({ status: "checking", detail: null });

  const check = useCallback(() => {
    setState({ status: "checking", detail: null });
    getHealth()
      .then(() => setState({ status: "connected", detail: null }))
      .catch((error) =>
        setState({
          status: error.code === "not_configured" ? "not_configured" : "failed",
          detail: error.message,
        }),
      );
  }, []);

  useEffect(check, [check]);
  return { ...state, retry: check };
}

const STATUS_TEXT = {
  checking: "Checking backend...",
  connected: "Backend connected",
  not_configured: "Frontend not configured",
  failed: "Backend unreachable",
};

export default function Header({ title, user, onSignOut }) {
  const backend = useBackendStatus();
  const down = backend.status === "failed" || backend.status === "not_configured";

  return (
    <header className="topbar">
      <div className="topbar__row">
        <p className="topbar__breadcrumb">
          <span className="topbar__crumb">Clinical Documentation</span>
          <ChevronRight size={14} aria-hidden="true" />
          <span className="topbar__current">{title}</span>
        </p>
        <div className="topbar__meta">
          <span className="badge badge--warning badge--outline">Demo environment</span>
          <span className={`connection connection--${backend.status}`} role="status" title={backend.detail ?? undefined}>
            {down ? <WifiOff size={15} aria-hidden="true" /> : <Wifi size={15} aria-hidden="true" />}
            {STATUS_TEXT[backend.status]}
          </span>
          {down && (
            <IconButton icon={RefreshCw} size="small" onClick={backend.retry}>
              Retry
            </IconButton>
          )}
          {user && (
            <span className="user-menu">
              <span className="user-menu__name" title={user.email}>
                <UserRound size={15} aria-hidden="true" />
                {user.name}
              </span>
              <IconButton icon={LogOut} size="small" variant="ghost" onClick={onSignOut}>
                Log out
              </IconButton>
            </span>
          )}
        </div>
      </div>
      {down && (
        <p className="topbar__problem" role="alert">
          {backend.status === "not_configured"
            ? "Set VITE_API_BASE_URL in frontend/.env (copy .env.example), then restart npm run dev."
            : `${backend.detail} Expected at ${import.meta.env.VITE_API_BASE_URL}.`}
        </p>
      )}
    </header>
  );
}
