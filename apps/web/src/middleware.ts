import { NextResponse, type NextRequest } from "next/server";

// The /api/* rewrite reaches the API from this service's address, so the API's rate limits
// would lump every visitor together. Name the visitor, and prove it is us with the shared
// secret (apps/api/app/rate_limit.py). Cloudflare sets CF-Connecting-IP; visitors cannot.
export function middleware(request: NextRequest) {
  const headers = new Headers(request.headers);
  headers.delete("x-iceberg-client-ip");
  headers.delete("x-iceberg-proxy-secret");

  const secret = process.env.API_PROXY_SECRET;
  const visitor = request.headers.get("cf-connecting-ip");
  if (secret && visitor) {
    headers.set("x-iceberg-client-ip", visitor);
    headers.set("x-iceberg-proxy-secret", secret);
  }
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: "/api/:path*" };
