import Link from "next/link";

import Lab from "../ui/Lab";

export default function Page() {
  return (
    <main style={{ maxWidth: 1200, margin: "0 auto", padding: "16px 24px" }}>
      <h1>CareSetu · Score &amp; demo</h1>
      <p>
        <Link href="/">← Review a discharge summary</Link>
      </p>
      <Lab />
    </main>
  );
}
