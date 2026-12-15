import { defineConfig, devices } from "@playwright/test";

// End-to-end: the real API (rules only, no Groq tokens) on :8000, saving to the
// hosted Supabase project from FULL_CODE/.env (adds test rows), and the website on :3000.
// cmd.exe (Windows) does not run "../.venv/..." paths: run from the project root,
// where .venv sits next to FULL_CODE/.
const PYTHON = process.platform === "win32" ? ".venv\\Scripts\\python" : ".venv/bin/python";

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  use: { baseURL: "http://localhost:3000" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `${PYTHON} -m uvicorn caresetu.api:app --port 8000`,
      cwd: "../..",
      url: "http://localhost:8000/health",
      // Rules only (no Groq tokens), and Piper audio (no ElevenLabs credits).
      env: { CARESETU_NO_LLM: "1", ELEVEN_LABS_API: "" },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm run dev",
      url: "http://localhost:3000",
      env: { NEXT_PUBLIC_API_URL: "http://localhost:8000" },
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
});
