# Deploying StudyFlow for testers

StudyFlow is two parts:

- **API** (`backend/`): FastAPI with Postgres when `DATABASE_URL` is set, otherwise SQLite. `backend/Dockerfile` packages it.
- **Web app** (`frontend/`): static files built by Vite (`npm run build` produces `frontend/dist`).

Deploy the API first, because the web app needs the API's address when it is built.

## How tester data works

- **Private workspaces:** every browser gets its own private workspace, a random 32-character id kept in that browser. The API stores each workspace separately (a Postgres schema when hosted, a SQLite file locally) and fills it with a sample week on first visit. No account is needed to start.
- **Optional sign-in:** **Profile › Save your plan** creates an account (email and password, or Google) through Neon Auth and saves the current plan to it. From then on:
  - **Other devices:** signing in on another device opens the same plan.
  - **Locked to the account:** the API only opens a saved plan for its owner. Each request carries a short-lived token, which the API checks against Neon Auth's public keys (`NEON_AUTH_URL`).
  - **Signing out:** the browser starts a fresh plan. Anyone who later opens the saved plan's id without signing in sees "Sign in to open it".
- **Moving devices without an account:** **Profile › Use on another device** copies a link containing the workspace id, for plans not saved to an account. Anyone holding that link can see and edit that plan, so testers should keep it private.
- **Lost plans:** an unsaved plan cannot be recovered once its browser data is cleared. A saved plan can, by signing in again.
- **Limits:**
  - **`MAX_WORKSPACES`:** caps how many workspaces can be created (default 1000). When it is reached, unsaved workspaces nobody has opened for `WORKSPACE_IDLE_DAYS` (default 30) are deleted to make room; plans saved to an account are never deleted. Only if none are idle do new visitors see "StudyFlow's test is full right now".
  - **`NEW_WORKSPACES_PER_IP_PER_DAY`:** how many new workspaces one network can start in 24 hours (default 5), so one visitor can't fill them all. The log stores a hash of the address, not the address.
  - **`RATE_LIMIT_PER_MINUTE`:** caps requests per IP address (default 240).
  - **Payload sizes:** the API validates request sizes, and calendar imports are capped at 2 MB.

## Current deployment (free)

- **Web app:** Vercel project `studyflow`, root `frontend`, at https://studyflow-kappa-ashen.vercel.app
- **API:** Vercel project `studyflow-api`, root `backend` (FastAPI preset), at https://studyflow-api-eight.vercel.app
- **Database:** Neon Postgres, free plan, project `studyflow` (aws-us-east-1). The API reads it from `DATABASE_URL`, using the pooled connection string.
- **Sign-in:** Neon Auth (Managed Better Auth) on the same Neon branch, with email and password plus Google. The web app reads its base URL from `VITE_NEON_AUTH_URL`, and the API from `NEON_AUTH_URL`. The site's address is on Neon Auth's trusted-domains list. Accounts are linked to plans in the `public.accounts` table.
- **Before a wider launch:**
  - **Google sign-in:** it uses Neon's shared Google credentials, which Neon intends for development. Set up your own Google OAuth app.
  - **Auth emails:** they use Neon's shared sender. Add your own SMTP if you turn on email verification or password reset.

Both Vercel projects redeploy on every push to `main`. With `DATABASE_URL` set, each workspace is its own Postgres schema (`ws_<id>`) instead of a SQLite file. Without it, the API falls back to SQLite files, as in local development.

## 1. API

**Free option (current):** deploy `backend/` as a second Vercel project with the FastAPI framework preset. Set `DATABASE_URL` to a free Neon Postgres pooled connection string, and set `ALLOWED_ORIGINS`. No disk is needed.

**Docker option:** use a host that runs a Docker image and offers a **persistent disk or volume**, for example Render, Railway or Fly.io. Persistent storage is usually a paid feature, and without it every redeploy erases all tester data. On Railway, also set `RAILWAY_RUN_UID=0`, because volumes mount as root and the image runs as a non-root user.

1. **Create the service:** create a web service from the `backend/` folder using its `Dockerfile`.
2. **Attach storage:** mount a persistent disk or volume at `/data`.
3. **Set the environment** (see `backend/.env.example`):
   - `ALLOWED_ORIGINS`: the exact address of the web app once it is deployed, for example `https://studyflow-test.netlify.app`, with no trailing slash. To begin with, set it to a placeholder and update it after step 2.
   - `STUDY_DATA_DIR=/data` (already the image default).
   - Optional: `MAX_WORKSPACES`, `NEW_WORKSPACES_PER_IP_PER_DAY`, `WORKSPACE_IDLE_DAYS`, `RATE_LIMIT_PER_MINUTE`.
4. **Check it:** after deploying, `https://<your-api>/api/health` should return `{"status":"ok"}`.

The image listens on `$PORT` when the host provides one, or on 8000 otherwise.

## 2. Web app

Use any static host, for example Netlify, Vercel or Cloudflare Pages.

- **Base directory:** `frontend`
- **Build command:** `npm ci && npm run build`
- **Publish directory:** `dist`
- **Environment variable:** `VITE_API_URL=https://<your-api>/api`. It is read at build time, so rebuild after changing it.

Then set the API's `ALLOWED_ORIGINS` to the web app's final address and redeploy the API.

## 3. Check before inviting testers

- **Live connection:** open the site; the header pill should say **Synced**, not Offline.
- **Isolation:** open it in a private window too. Each window should have its own sample week, and a task added in one must not appear in the other.
- **Device link:** use **Use on another device** to open the same plan on a phone.
- **Calendar import:** import an `.ics` file and check that its classes appear.
- **Reminders:** reminders only appear while StudyFlow is open in a tab. Tell testers this, because there are no push notifications yet.

## Known limits of the test version

- **Unsaved plans:** until a plan is saved to an account, its workspace link is the only key to it.
- **Rate limits in memory:** they reset when the API restarts and are counted per server instance.
- **Free hosting:** the database can take a moment to wake after being idle.
- **The assistant is rule-based:** it is a command reader, not an AI model, and it says so.
