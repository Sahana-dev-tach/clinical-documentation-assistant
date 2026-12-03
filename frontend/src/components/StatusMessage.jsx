import { CircleAlert, CircleCheck, Info, LoaderCircle, TriangleAlert } from "lucide-react";

const ICONS = {
  info: Info,
  success: CircleCheck,
  warning: TriangleAlert,
  error: CircleAlert,
  loading: LoaderCircle,
};

// A message for loading, info, success, warning, and error states.
export default function StatusMessage({ tone = "info", title, children }) {
  const isAlert = tone === "error" || tone === "warning";
  const Icon = ICONS[tone] ?? Info;
  return (
    <div className={`status status--${tone}`} role={isAlert ? "alert" : "status"}>
      <Icon className={`status__icon${tone === "loading" ? " spin" : ""}`} size={18} aria-hidden="true" />
      <div className="status__content">
        {title && <p className="status__title">{title}</p>}
        {children && <div className="status__body">{children}</div>}
      </div>
    </div>
  );
}
