import { useEffect, useState } from "react";

export type MatterTab = "documents" | "findings" | "reports" | "drafting" | "members" | "audit";
export type DocTab = "summary" | "ask" | "review" | "text";

export type Route =
  | { name: "matters" }
  | { name: "new-matter" }
  | { name: "matter"; matterId: number; tab: MatterTab }
  | { name: "document"; matterId: number; docId: number; tab: DocTab }
  | { name: "research"; researchId?: number };

export const MATTER_TABS: MatterTab[] = ["documents", "findings", "reports", "drafting", "members", "audit"];
export const DOC_TABS: DocTab[] = ["summary", "ask", "review", "text"];

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "research") {
    const id = Number(parts[1]);
    return Number.isInteger(id) && id > 0 ? { name: "research", researchId: id } : { name: "research" };
  }
  if (parts[0] === "matters") {
    if (parts[1] === "new") return { name: "new-matter" };
    const matterId = Number(parts[1]);
    if (Number.isInteger(matterId) && matterId > 0) {
      if (parts[2] === "documents" && parts[3]) {
        const docId = Number(parts[3]);
        if (Number.isInteger(docId) && docId > 0) {
          const tab = DOC_TABS.includes(parts[4] as DocTab) ? (parts[4] as DocTab) : "summary";
          return { name: "document", matterId, docId, tab };
        }
      }
      const tab = MATTER_TABS.includes(parts[2] as MatterTab) ? (parts[2] as MatterTab) : "documents";
      return { name: "matter", matterId, tab };
    }
  }
  return { name: "matters" };
}

export function href(route: Route): string {
  switch (route.name) {
    case "matters":
      return "#/matters";
    case "new-matter":
      return "#/matters/new";
    case "matter":
      return `#/matters/${route.matterId}/${route.tab}`;
    case "document":
      return `#/matters/${route.matterId}/documents/${route.docId}/${route.tab}`;
    case "research":
      return route.researchId ? `#/research/${route.researchId}` : "#/research";
  }
}

export function navigate(route: Route) {
  const target = href(route);
  if (window.location.hash !== target) window.location.hash = target;
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
