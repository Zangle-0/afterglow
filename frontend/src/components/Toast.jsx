import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

const ToastContext = createContext(() => {});

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }) {
  const [toast, setToast] = useState(null);
  const timerRef = useRef(null);

  const dismiss = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    setToast(null);
  }, []);

  const showToast = useCallback((message, action = null, duration = 4200) => {
    if (timerRef.current) clearTimeout(timerRef.current);
    setToast({ message, action, id: Date.now() });
    timerRef.current = setTimeout(() => {
      setToast(null);
      timerRef.current = null;
    }, duration);
  }, []);

  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current);
  }, []);

  const runAction = async () => {
    if (!toast || !toast.action) return;
    const action = toast.action;
    const actionToastId = toast.id;
    try {
      await action.onClick();
    } finally {
      // Only close this toast if the action did not replace it with a
      // fresh confirmation toast (e.g. "已恢复上墙").
      setToast((current) => (current && current.id === actionToastId ? null : current));
    }
  };

  return (
    <ToastContext.Provider value={showToast}>
      {children}
      <div
        className={`toast ${toast ? "show" : ""}`}
        role="status"
        aria-live="polite"
      >
        <span>{toast?.message || ""}</span>
        {toast?.action ? (
          <button type="button" onClick={runAction}>
            {toast.action.label}
          </button>
        ) : null}
      </div>
    </ToastContext.Provider>
  );
}
