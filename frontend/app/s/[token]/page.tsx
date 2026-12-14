import type { Metadata } from "next";
import { Suspense } from "react";

import ShareUnlock from "../../ui/ShareUnlock";

// The QR code's page. Not indexed, no link preview text, no referrer: a
// messaging app that fetches the link sees only this title.
export const metadata: Metadata = {
  title: "CareSetu",
  description: null,
  robots: { index: false, follow: false, nocache: true },
  referrer: "no-referrer",
};

export default function Page({ params }: PageProps<"/s/[token]">) {
  return (
    <main style={{ maxWidth: 900, margin: "0 auto", padding: "16px" }}>
      <h1>CareSetu · My medicine sheet</h1>
      <Suspense fallback={<p>Loading…</p>}>
        <UnlockFor params={params} />
      </Suspense>
    </main>
  );
}

async function UnlockFor({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <ShareUnlock token={token} />;
}
