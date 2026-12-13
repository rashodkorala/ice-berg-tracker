// The /api/* rewrite reaches the API from this service's address, so the API's rate limits
// would lump every visitor together. The website names the visitor in CLIENT_IP_HEADER and
// proves it is the website with the shared secret (apps/api/app/rate_limit.py). That is only
// safe when the header we read the visitor from is one the visitor cannot choose, and which
// header that is depends on the platform in front of us.

export const CLIENT_IP_HEADER = "x-iceberg-client-ip";
export const PROXY_SECRET_HEADER = "x-iceberg-proxy-secret";

export type HostEnv = {
  RENDER?: string;
  VERCEL?: string;
  API_PROXY_SECRET?: string;
};

/**
 * The request header that holds the connecting visitor's address on this host, or null when
 * no header on this host can be trusted.
 *
 * - Render (sets RENDER=true): every request passes Cloudflare, which sets CF-Connecting-IP
 *   to the address that connected to it and refuses requests that bring their own.
 * - Vercel (sets VERCEL=1): Vercel overwrites X-Forwarded-For with the client's address and
 *   does not forward one the client sent, "to prevent IP spoofing"
 *   (https://vercel.com/docs/headers/request-headers#x-forwarded-for).
 * - Anything else (local dev, tests, an unknown platform, or both flags at once): nothing in
 *   front of us is known to strip a visitor's own header, so we vouch for no address.
 */
export function trustedVisitorHeader(env: HostEnv): string | null {
  const onRender = env.RENDER === "true";
  const onVercel = env.VERCEL === "1";
  if (onRender && !onVercel) return "cf-connecting-ip";
  if (onVercel && !onRender) return "x-forwarded-for";
  return null;
}

// Not an address parser: it only refuses values that cannot be one address, such as an empty
// header, a comma-separated list, or a header sent twice (which Headers joins with ", ").
function isSingleAddress(value: string): boolean {
  return /^[^\s,]+$/.test(value);
}

/** The headers to send upstream: incoming ones with the visitor named only when we can vouch for them. */
export function headersForApi(incoming: Headers, env: HostEnv): Headers {
  const headers = new Headers(incoming);
  headers.delete(CLIENT_IP_HEADER);
  headers.delete(PROXY_SECRET_HEADER);

  const secret = env.API_PROXY_SECRET;
  const trustedHeader = trustedVisitorHeader(env);
  const visitor = trustedHeader ? headers.get(trustedHeader) : null;
  if (secret && visitor !== null && isSingleAddress(visitor)) {
    headers.set(CLIENT_IP_HEADER, visitor);
    headers.set(PROXY_SECRET_HEADER, secret);
  }
  return headers;
}
