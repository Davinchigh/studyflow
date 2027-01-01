# Architecture

StudyFlow is a study planner with two parts: a React web app and a FastAPI service. This note describes how the code is laid out after the restructure, what each part owns, and why the split exists.

The goal of the layout is that a change in one place stays in that place. A new task field should touch the task schema, the task store, and the board. It should not require reading the timer, the sign-in dialog, or workspace setup.

## How a request moves

```mermaid
flowchart LR
    UI[React screens] --> Hooks[Hooks and plan state]
    Hooks --> Client[API client]
    Client -->|JSON /api| Routes[FastAPI routes]
    Routes --> Services[Services]
    Services --> Store[Data access]
    Store --> DB[(SQLite or Postgres)]
    Routes --> Auth[Sign-in check]
    Services --> Planner[Schedule and command rules]
    Services --> AI[Gemini client]
```

The browser never talks to the database. Routes never run SQL. Services never parse HTTP. The planner never knows about workspaces or sign-in.

## Backend

The API lives in `backend/app/`. `main.py` only builds the FastAPI app: it registers middleware and includes the routers. `uvicorn app.main:app` is still the process entry.

| Module | Owns | Why it is separate |
|---|---|---|
| `config.py` | Environment settings: database URL, data folders, CORS origins, rate limits, AI daily caps | Every other module reads settings from one place. Tests patch this module when they need a different limit. |
| `db.py` | Opening a connection, the request-scoped database, creating tables, seeding the sample week | Schema and seed data change together. Routes should not know whether the store is SQLite or Postgres. |
| `pg.py` | Making Postgres look like SQLite to the rest of the API | Hosted plans use one schema per workspace. Local plans use one SQLite file. The same queries run on both. |
| `workspaces.py` | Creating a workspace on first use, daily new-plan limits, freeing idle unsaved plans, the accounts tables, AI usage counts | These rules protect a public test from being filled up. They are not study-planning rules. |
| `auth.py` | Checking an optional Neon Auth token | Sign-in is optional. Token checks stay in one file so a change to Neon Auth does not touch task routes. |
| `middleware.py` | Rate limiting, workspace and sign-in checks, security headers, CORS | Every `/api` request passes through the same gate before a route runs. |
| `schemas.py` | Request bodies and field limits | Validation belongs at the edge. Services receive already-checked data. |
| `routes/` | One router per resource: health, account, tasks, sessions, events, plan, insights, assistant, timetable | A route reads the request, calls a service, and returns the result. It does not contain planning rules. |
| `services/` | Business logic for tasks, sessions, events, insights, the assistant, timetable reading, and saved plans | This is where "what should happen" lives. Two routes that need the same rule call the same service. |
| `planner/` | Agenda dates, `.ics` import, study sessions before a test, and the plain-text command parser | These rules are about calendars and wording. They run against an open database connection and do not know about HTTP. |
| `ai.py` | Calling Google Gemini for free-text commands and timetable files | The rest of the app treats Gemini as optional. When it is off or busy, the command parser still works. |

### Planner package

`planner.py` used to mix four jobs. They now sit in:

- `planner/agenda.py`: expand weekly classes into dated occurrences
- `planner/ics.py`: read an iCalendar export
- `planner/sessions.py`: plan, relink, and remove study sessions for a test
- `planner/when.py`: pull dates, weekdays, times, and durations out of a sentence
- `planner/commands.py`: turn a student message into a plan change

`planner/__init__.py` re-exports the names other modules already used, so callers still write `planner.parse_ics` or `planner.plan_for_test`.

### Data

A workspace is the unit of storage. Locally it is `data/ws_<id>.db`. Hosted, it is the Postgres schema `ws_<id>`. Account ownership, the workspace log, and AI usage live beside the workspaces: the main SQLite file, or the Postgres `public` schema.

Tables in each workspace:

- `study_tasks`: deadlines, estimates, completion, and the test a study session belongs to
- `focus_sessions`: completed timer blocks, keyed so a retry cannot record twice
- `events`: weekly classes, tests, and one-off dates
- `assistant_undo`: one snapshot so the last assistant change can be reversed

## Frontend

The web app lives in `frontend/src/`. `main.jsx` only mounts the root. `App.jsx` wires hooks to screens. Screens do not fetch; hooks do.

| Area | Owns | Why it is separate |
|---|---|---|
| `api/` | Workspace id, authenticated `fetch`, the API base URL | Every network call goes through one client, including the retry after an expired sign-in token. |
| `auth.js` | Neon Auth session and JWT cache | Sign-in is optional. The rest of the app asks for a token or a user and does not talk to Neon directly. |
| `lib/` | Dates, minute labels, task filters, subject colours, browser checks | Pure helpers can be tested without rendering the page. |
| `hooks/` | Plan loading, account state, the focus timer, theme, section tracking, reminders | State that several screens share lives in a hook, not in a 1000-line component. |
| `components/` | Presentational pieces: header, Now, board, week, progress, schedule, dialogs | A screen receives data and callbacks. Changing a label does not risk the refresh queue. |
| `three/` | Lazy 3D sky and timer ring | The page is complete without WebGL. These files stay isolated so a shader change cannot break task saving. |
| `styles.css` | Layout, theme, and glass | Visual rules stay in CSS. Components keep the same class names as before. |

### Why the App is still a coordinator

Some state is shared: the open task, the timer, whether the welcome screen is showing, and the plan reload. `App.jsx` holds that wiring. It does not contain the board markup, the timer tick, or the fetch logic.

Section tracking stays outside React's main tree on purpose. Scrolling updates the tab bar and the page heading only, so the plan does not re-render on every scroll.

## Tests

Backend tests live in `backend/tests/`. They call the ASGI app or the planner directly. After the split, tests import the module that owns the behaviour (`app.db`, `app.workspaces`, `app.config`) rather than reaching into `main.py`.

New tests cover logic that moved out of the old single files: insight totals, command date parsing, timetable item cleaning, and the frontend date and filter helpers.

Frontend unit tests use Node's built-in test runner. The production build is still `npm run build`.

## What this restructure does not change

- API paths, status codes, and JSON shapes
- Workspace ids, sign-in, and saved-plan rules
- SQLite locally and Postgres when `DATABASE_URL` is set
- The Vite app, Vercel headers, and Docker entry `uvicorn app.main:app`
- Deploy settings in `docs/DEPLOY.md`, `frontend/vercel.json`, and the Docker image command
