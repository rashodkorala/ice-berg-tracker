import { NextResponse, type NextRequest } from "next/server";

import { headersForApi } from "./visitor-ip";

export function middleware(request: NextRequest) {
  // Read from the server's environment at run time: the build does not inline them.
  const headers = headersForApi(request.headers, {
    RENDER: process.env.RENDER,
    VERCEL: process.env.VERCEL,
    API_PROXY_SECRET: process.env.API_PROXY_SECRET,
  });
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: "/api/:path*" };
