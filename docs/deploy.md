# Deploy (Chunk 19)

Free tiers only, no card, no Docker. The website is on Vercel; the API is on
Render; the database and files stay on the hosted Supabase project.

| Part | Host | Free limits (checked 2026-12-14) |
|---|---|---|
| Website (`frontend/`) | Vercel Hobby | non-commercial use |
| API (`backend/`) | Render free web service | 512 MB, sleeps after 15 min idle (about 1 min to wake), 750 h a month |
| Database, files | Supabase (already set up) | |

Keys are typed into the Render dashboard by a team member, never into git or
the website. The website gets only the API's address.

## 1. API on Render

1. Sign in at <https://render.com> with GitHub.
2. **New → Blueprint**, pick the `caresetu` repository, branch `main`. Render
   reads `render.yaml` and asks for the values marked `sync: false`:
   - `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `GROQ_API_KEY`, `ELEVEN_LABS_API`:
     the same values as in your local `.env`.
   - `PUBLIC_URL`: put `http://localhost:3000` for now; step 3 changes it.
   - `SENTRY_DSN`: leave empty, or paste a DSN from a free Sentry project
     (sentry.io → Projects → Create → Python/FastAPI → Client Keys).
3. **Apply.** The first build takes a few minutes. When it is live, open
   `https://<name>.onrender.com/health`: it must answer `{"status":"ok"}`.
4. Send the API address to Claude, who checks that a fridge sheet PDF is made
   there. *Unverified until then: whether Render's Python environment has the
   libraries WeasyPrint needs (Pango).*

Not on the server: Piper's voices (126 MB, not in git). Audio uses ElevenLabs;
if ElevenLabs fails, the API answers "Audio is not available right now."

## 2. Website on Vercel

1. Sign in at <https://vercel.com> with GitHub.
2. **Add New → Project**, import `caresetu`.
3. **Root Directory:** `frontend`. Framework: Next.js (found by itself).
4. **Environment variable:** `NEXT_PUBLIC_API_URL` = the Render address from
   step 1 (`https://<name>.onrender.com`, no slash at the end). Nothing else.
5. **Deploy.** Note the address (`https://<project>.vercel.app`).

## 3. Connect them

1. Render → the service → **Environment** → set `PUBLIC_URL` to the Vercel
   address → **Save, rebuild and deploy**. It is both the address in the QR
   code and the only website allowed to call the API.
2. Send the Vercel address to Claude for the end-to-end check: upload →
   review → publish → sheet PDF in Hindi → audio → share link with PIN.

## Later changes

Both hosts redeploy by themselves when `main` changes on GitHub.
