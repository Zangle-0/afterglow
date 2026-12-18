import { useEffect } from "react";
import AdminPage from "./pages/AdminPage.jsx";
import GuestPage from "./pages/GuestPage.jsx";
import ScreenPage from "./pages/ScreenPage.jsx";
import Brand from "./components/Brand.jsx";
import { ToastProvider } from "./components/Toast.jsx";
import { RouterProvider, useRouter } from "./router.jsx";
import { LocaleProvider, useI18n } from "./i18n/index.jsx";

function parseRoute(pathname) {
  const path = (pathname || "/").replace(/\/+$/, "") || "/";
  if (path === "/") return { name: "home" };
  if (path === "/admin" || path === "/admin/login") return { name: "admin", eventId: null };
  let match = path.match(/^\/admin\/events\/([^/]+)$/);
  if (match) {
    return { name: "admin", eventId: safeDecode(match[1]) };
  }
  match = path.match(/^\/e\/([^/]+)\/screen$/);
  if (match) return { name: "screen", eventId: safeDecode(match[1]) };
  match = path.match(/^\/e\/([^/]+)$/);
  if (match) return { name: "guest", eventId: safeDecode(match[1]) };
  return { name: "not_found" };
}

function safeDecode(value) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function HomeRedirect() {
  const { navigate } = useRouter();
  const { t } = useI18n();
  useEffect(() => {
    navigate("/admin", { replace: true });
  }, [navigate]);
  return (
    <div className="state-page">
      <div className="state-top">
        <Brand />
      </div>
      <div className="state-card">
        <div className="spinner" aria-hidden="true" />
        <p>{t("app.redirecting")}</p>
      </div>
    </div>
  );
}

function NotFoundPage() {
  const { navigate } = useRouter();
  const { t } = useI18n();
  return (
    <div className="state-page">
      <div className="state-top">
        <Brand />
      </div>
      <div className="state-card">
        <h1>{t("app.notFoundTitle")}</h1>
        <p className="pd">{t("app.notFoundBody")}</p>
        <button type="button" className="btn btn-main" onClick={() => navigate("/admin")}>
          {t("app.goAdmin")}
        </button>
      </div>
    </div>
  );
}

function Routes() {
  const { path } = useRouter();
  const route = parseRoute(path);
  if (route.name === "home") return <HomeRedirect />;
  if (route.name === "admin") return <AdminPage key={route.eventId || "list"} eventId={route.eventId} />;
  if (route.name === "guest") return <GuestPage key={route.eventId} eventId={route.eventId} />;
  if (route.name === "screen") return <ScreenPage key={route.eventId} eventId={route.eventId} />;
  return <NotFoundPage />;
}

export default function App() {
  return (
    <LocaleProvider>
      <ToastProvider>
        <RouterProvider>
          <Routes />
        </RouterProvider>
      </ToastProvider>
    </LocaleProvider>
  );
}
