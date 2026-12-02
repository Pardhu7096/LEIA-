import { NextResponse, type NextRequest } from "next/server";
import { isPreviewAuthorized, PREVIEW_REALM, previewMode } from "./lib/preview-gate";

const NOINDEX = "noindex, nofollow, noarchive";

function blocked(status: 401 | 503, body: string, extra: Record<string, string> = {}) {
  return new NextResponse(body, {
    status,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Robots-Tag": NOINDEX,
      ...extra,
    },
  });
}

// No matcher: in preview mode every request is gated, including direct listing URLs,
// static assets and Server Function POSTs.
export function proxy(request: NextRequest) {
  const mode = previewMode();
  if (mode === "off") return NextResponse.next();

  if (request.nextUrl.pathname === "/robots.txt") {
    return new NextResponse("User-agent: *\nDisallow: /\n", {
      headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": NOINDEX },
    });
  }
  if (mode === "misconfigured") return blocked(503, "This preview is not available.");
  if (!isPreviewAuthorized(request.headers.get("authorization"))) {
    return blocked(401, "Sign in to view this preview.", {
      "WWW-Authenticate": `Basic realm="${PREVIEW_REALM}", charset="UTF-8"`,
    });
  }

  // Signed-in responses must never sit in a shared cache, including the prerendered home page.
  const response = NextResponse.next();
  response.headers.set("X-Robots-Tag", NOINDEX);
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}
