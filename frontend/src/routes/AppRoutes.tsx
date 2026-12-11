import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { FoundationShell } from "@/components/layout/FoundationShell";
import { FoundationStatusPage } from "@/features/dashboard/FoundationStatusPage";

export function AppRoutes() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<FoundationShell />}>
          <Route path="/" element={<FoundationStatusPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
