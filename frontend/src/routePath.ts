// Pages are upper case internally (ROUTE_MAP) and lower case in the URL (/agents/orchestration);
// the router (router.tsx) redirects an upper-case page to this form. Both segments are encoded,
// since a page can come from the URL.
export const routePath = (module: string, sub?: string, id?: string) =>
  `/${module}${sub ? `/${encodeURIComponent(sub.toLowerCase())}` : ''}${sub && id ? `/${encodeURIComponent(id)}` : ''}`;
