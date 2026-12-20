import { useEffect } from "react";
import { setPage } from "./monitor";
import { emit } from "./monitor";

/** Registers what the student is looking at so the assistant and monitor know ("lesson", "mock-test", ...). */
export function usePageContext(feature: string, label = "") {
  useEffect(() => {
    setPage(window.location.pathname, feature, label);
    emit("page_view", { path: window.location.pathname, feature });
  }, [feature, label]);
}
