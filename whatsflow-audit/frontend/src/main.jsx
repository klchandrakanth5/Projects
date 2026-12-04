/**
 * React DOM entry point configuring TanStack QueryClientProvider and global styles.
 * [Part: Frontend Bootstrap & Query Cache]
 */

// Import StrictMode to highlight potential React lifecycle issues during development.
import { StrictMode } from "react";

// Import createRoot from React 19 DOM client API.
import { createRoot } from "react-dom/client";

// Import TanStack QueryClient and Provider for API caching, background polling, and invalidation.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

// Import global dark observability console stylesheet.
import "./index.css";

// Import root App router component.
import App from "./App.jsx";

// Configure shared QueryClient with sensible retry and staleTime defaults for live ops views.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 3000,
    },
  },
});

// Mount React SPA into #root DOM node.
createRoot(document.getElementById("root")).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
