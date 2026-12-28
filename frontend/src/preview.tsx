import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { StatusPage } from "./StatusPage";
import { ApiProvider } from "./api/ApiProvider";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ApiProvider>
      <StatusPage />
    </ApiProvider>
  </StrictMode>,
);
