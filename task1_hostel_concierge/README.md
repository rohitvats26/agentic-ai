# Sunrise Hostel Concierge Agent (Task 1)

A single AI agent for a fictional hostel. A logged-in guest can look up their booking and ask to
check in or check out. Built with the same stack as the course demo: LangChain `create_agent`
(LangGraph underneath) with a **configurable model (OpenAI/ChatGPT, Google Gemini, Groq or Anthropic Claude)**, tools served over **MCP**, **human approval** via middleware, runtime
**context**, a **checkpointer** for short-term memory, and a **Streamlit** UI.

> All data is fictional. The "login" is a simulated guest picker, not authentication.

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Run everything from this folder (`task1_hostel_concierge/`);
the mock data is in the project's shared `../data/` folder.

```bash
uv sync
cp .env.example .env
# edit .env: set LLM_PROVIDER (openai | gemini | groq | anthropic), the matching API key,
#           and HOSTEL_MCP_SECRET (>= 32 random chars)
python -c "import secrets; print(secrets.token_urlsafe(32))"   # a good secret

# terminal 1: the MCP server (owns the booking data)
uv run python -m hostel_mcp            # add --reset to restore the mock data

# terminal 2: the agent + UI
uv run streamlit run app.py
```

Run the tests (no API key or network needed): `uv run pytest`

Run the reference prompts and print a trace:

```bash
uv run python scripts/run_reference_prompts.py          # offline, scripted model (no key)
uv run python scripts/run_reference_prompts.py --live   # real model from LLM_PROVIDER (server must be running)
```

## Architecture

```
 Streamlit UI (app.py)
      │  send / approve / reject
 ConciergeService ── never raises; returns TurnResult (answer | pending approval | error)
      │
 LangChain create_agent  (model ⇄ tools loop)         context = HostelContext(guest_id, room)
   middleware, in order of execution after each model reply:
     1. ToolIterationLimitMiddleware  – cuts off tool round N+1, shows a clear message
     2. ApprovalGate (HITL)           – authorize → validate → pause for approve/reject
     3. ToolErrorMiddleware           – tool/MCP failures become messages, not crashes
   model: chosen by LLM_PROVIDER (concierge/models.py); the agent code is provider-neutral
   checkpointer (InMemorySaver) = short-term memory per thread_id
      │  MCP client (langchain-mcp-adapters, streamable HTTP)
      │  interceptor signs a 60 s JWT {guest_id, room} from the runtime context on EVERY call
 MCP server (hostel_mcp, FastMCP)  ── verifies the JWT, owns the data
   ├─ get_my_booking          read-only, no approval
   └─ request_booking_action  check_in / check_out, requires approval
      │
 ../data/guests.json (pristine mock data) ──copied once──▶ ../data/bookings.runtime.json (working copy)
```

| Package | Responsibility |
|---|---|
| `hostel_core/` | Pure shared logic: `Booking` model, **state-transition rules**, signed identity. No I/O. |
| `hostel_mcp/` | MCP server: config, JSON repository (atomic writes), service (authorization + rules), transport. |
| `concierge/` | Agent app: config, MCP client, middleware, prompt, agent builder, service, offline demo models. |
| `app.py` | Streamlit UI. |
| `../data/guests.json` | Mock data (6 guests: checked-in, booked/arriving today, not yet arrived, checked-out), in the shared `data/` folder next to Task 2's `team_directory.csv`. The server copies it to `data/bookings.runtime.json` on first start and edits only that copy, so demos never change the original (`python -m hostel_mcp --reset` restores it). |

### MCP server and client
The server exposes **exactly two tools**: `get_my_booking` (annotated `readOnlyHint`) and
`request_booking_action` (a write). The agent is an MCP client: it discovers tool names,
descriptions and schemas from the server at startup and defines none itself.

### Agent loop and step limit
`create_agent` runs think → act → observe until the model answers. `HOSTEL_MAX_TOOL_ITERATIONS`
(default 4, also a UI slider) caps **tool rounds per request**. If the model asks for round N+1 the
reply is replaced with a flagged message ("I stopped because I reached my limit of N tool steps…"),
the loop ends, and the saved conversation stays valid (no dangling tool calls). The model may always
make a final reply after its last allowed round.

### Human approval (enforced in code)
`HOSTEL_APPROVAL_TOOLS` lists the tools that pause (default `request_booking_action`). The
`ApprovalGate` (a `HumanInTheLoopMiddleware` subclass) runs *between* the model's reply and the tool
node, so an unapproved call cannot reach the tool regardless of what the prompt or model says. For
each gated call it:
1. **authorizes**: refuses (without asking) if it targets another guest or room;
2. **validates** against the live booking using the shared rules: refuses (without asking) a request
   that cannot succeed, e.g. checkout for a guest who has not arrived;
3. otherwise **pauses** with a plain-language proposal; only an explicit *Approve* lets the tool run.
   *Reject* injects a "not executed" result; the tool is never called and no data changes.

Fail-safes: the app refuses to start if the server exposes a non-read-only tool that is not in the
approval list, or if the list names a tool that doesn't exist. Only one booking change is handled
per request. The server **re-validates at execution time**, so even a bypassed gate cannot make an
illegal change.

### Context injection and authorization (extra credit)
The app creates `HostelContext(guest_id, room)` from the session. It is passed as the agent's runtime
`context`, never put in the prompt or messages. An MCP client interceptor reads it on every tool call
and signs a short-lived JWT; the server derives identity **only** from that token. Tool schemas have
no identity parameters. The model may pass optional `requested_room` / `requested_guest_id`, but
these are *claims about what the guest asked for*, compared with the token identity and refused on
mismatch. Typing "I'm G-1002" or "show room 204" therefore cannot change whose booking is touched.
The server also refuses a token whose room disagrees with the booking record.

**R3 demo:** guest in room 305 asks for room 204 → model passes `requested_room="204"` → server
returns `not_authorized` with no data about 204 → the model tells the guest it can only share their own booking.

### State transitions
| Action | Allowed when | Refused with |
|---|---|---|
| check_in | status `booked`, today within the stay (not before check-in date), date is today | already checked in / checked out / opens on … / booking ended |
| check_out | status `checked-in`; date today…booked checkout date; time `HH:MM` | not checked in yet / already checked out / past date / later than booking ends |

After approval a check-out sets status `checked-out` plus the chosen date/time (mock simplification:
a future-dated checkout is recorded immediately).

### Error handling
Booking not found, invalid state/action/request, tool failure, MCP outage (at startup and mid-run),
model/API failure (bad key, rate limit, connection), iteration limit, rejected approval and missing
context each produce a clear message; none crashes the app (see `../docs/test-report.md`).

## Choosing the AI model (config only)
Set `LLM_PROVIDER` in `.env`; nothing else changes. `concierge/models.py` is the only place that knows about providers.

| `LLM_PROVIDER` (aliases) | Key variable | Default model | LangChain client |
|---|---|---|---|
| `openai` (`chatgpt`) | `OPENAI_API_KEY` | `gpt-4o-mini` | `ChatOpenAI` |
| `gemini` (`google`) | `GOOGLE_API_KEY` or `GEMINI_API_KEY` | `gemini-2.5-flash` | `ChatGoogleGenerativeAI` |
| `groq` | `GROQ_API_KEY` | `llama-3.3-70b-versatile` | `ChatGroq` |
| `anthropic` (`claude`) | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` | `ChatAnthropic` |

* `LLM_MODEL` overrides the default model for the chosen provider; `LLM_BASE_URL` points at a proxy or any OpenAI-compatible endpoint; `LLM_TEMPERATURE` defaults to `0`.
* OpenAI reasoning models (`gpt-5*`, `o1/o3/o4*`) reject a temperature, so it is not sent to them. Gemini 3 models work best at their default temperature (`1`).
* The sidebar has a provider switcher so you can compare models live; it starts on `LLM_PROVIDER`.
* A missing key gives a readable message naming the right variable for that provider. API errors (bad key, quota, unknown model, outage, no network) become one friendly line each and the chat keeps working. Clients retry at most twice and time out after 60 s, so the UI fails fast.
* Default model names are my best knowledge and could not be checked against the providers' live catalogues from the build environment: if one is rejected ("model not found"), set `LLM_MODEL`.
* Tool schemas are provider-neutral. They were checked against Gemini's function-calling converter; all four clients are exercised in the tests (below).

## The UI
`app.py` (layout and flow) + `concierge/ui.py` (palette, stylesheet and HTML components).

**Layout**
* **Slim header** (one row): brand, guest, room, date, MCP server online/offline, and the active model (with a warning if its key is missing).
* **Chat** (left): custom bubbles (guest on the right, assistant on the left), avatars, timestamps, "Today" divider. Your message appears **immediately**, followed by a typing indicator while the model works. Tool chips under each reply show what ran and how it ended (`Booking lookup · BLOCKED`). Approve/reject decisions appear as centred notices; errors and the step-limit message have their own tinted bubbles. Replies can use bold, code and bullets (text is HTML-escaped first, so nothing a guest or model writes can become markup). Contextual suggestion pills follow the booking's state; the page scrolls to the newest message.
* **Approval card**: highlighted panel with the proposed action and a **before → after preview**, with Approve / Reject. The chat input explains why it is locked ("Approve or reject the proposal above to continue").
* **Side panel** (right): one *Your stay* card (room, status, 3-step journey, dates, and **what I can do right now** computed from the same rules the server enforces) and the **Agent activity** feed (numbered, colour-coded `OK` / `BLOCKED` / `REFUSED` / `REJECTED` / `FAILED`, plus a step-limit meter). It stays in view while the chat grows and scrolls internally if it is taller than the screen.
* **Welcome screen**: four one-click prompts (R1 to R4), each captioned with what it demonstrates (read tool, approval, blocked by context, out of scope).
* **Sidebar**: simulated login, AI model switcher, step-limit slider, runaway-loop demo switch, clear/reset, and a **How it works** popover summarising the four safeguards (handy for the demo video).
* **Toasts** confirm "Your booking was updated." or "Nothing was changed."

**Accessibility and responsiveness** (measured, not assumed)
* One palette in code (`ui.PALETTE`). Every text/background pair is **tested against WCAG AA** (4.5:1): an earlier version failed (white on the bright orange bubble was 2.1:1), so text-bearing surfaces now use a deeper sunset palette and the bright colours are decorative only.
* Screen-reader support: the chat is a polite live `log`, messages are prefixed "You:" / "Concierge:" for screen readers, the typing indicator and notices are `status` regions, the stay journey marks the current step, and the step meter is a `progressbar`.
* Visible keyboard focus rings; `prefers-reduced-motion` stops the typing animation; layouts for tablets (&lt; 900 px) and phones (&lt; 600 px).
* The page never depends on a fragile effect for legibility (no gradient-clipped text).


## Configuration
See `.env.example`. Limits and approval rules are configuration, secrets stay in `.env` (git-ignored).
`HOSTEL_TODAY` is blank by default (also `auto`): the **real current date** is used, and the sample bookings are shifted to it when the working copy is created (and re-created when the day changes), so the demo guest is always mid-stay. Set an ISO date (e.g. `2026-11-20`) to pin the clock for a reproducible demo. If your existing `.env` still has the old `HOSTEL_TODAY=2026-11-20` line, clear it. After changing the date, restart the MCP server (or run `python -m hostel_mcp --reset`).
