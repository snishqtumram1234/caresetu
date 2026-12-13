import Link from "next/link";

import Review from "./ui/Review";

export default function Page() {
  return (
    <main style={{ maxWidth: 1200, margin: "0 auto", padding: "16px 24px" }}>
      <h1>CareSetu · Review a discharge summary</h1>
      <p>
        <Link href="/score">Score &amp; demo →</Link>
      </p>
      <Review />
    </main>
  );
}
