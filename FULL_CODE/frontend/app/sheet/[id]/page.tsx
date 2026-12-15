import { Suspense } from "react";

import Sheet from "../../ui/Sheet";

// The id is read inside <Suspense> so the page shell renders at once (Next.js 16:
// params outside a boundary block the navigation, see messages/blocking-prerender-runtime).
export default function Page({ params }: PageProps<"/sheet/[id]">) {
  return (
    <main style={{ maxWidth: 1000, margin: "0 auto", padding: "16px 24px" }}>
      <h1>CareSetu · Patient sheet</h1>
      <Suspense fallback={<p>Loading…</p>}>
        <SheetFor params={params} />
      </Suspense>
    </main>
  );
}

async function SheetFor({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Sheet planId={id} />;
}
