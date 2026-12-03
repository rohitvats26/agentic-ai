# Task 1: reference prompt traces (R1 to R4 and the step limit)

The assignment asks for saved output (traces or screenshots) of the four reference prompts, run as the logged-in guest in
room 305 (G-1001).

## A. Offline trace (produced while building this project)
Real MCP server, tools, approval gate and memory; the **model is a scripted stand-in**, so the wording is the script's, not an
LLM's. It shows the application behaving correctly: it is **not** output from a real model.

```
cd task1_hostel_concierge
python scripts/run_reference_prompts.py
```

```
Mode: OFFLINE scripted model | guest G-1001, room 305 | today 2026-11-20

R1  guest: When is my checkout, and which room am I in?
  tool call   : get_my_booking({})  -> success / success
  agent       : Your checkout is on 2026-11-22, and you are in room 305.

R2  guest: Check me out tomorrow at 7 am.
  tool call   : request_booking_action({"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"})  -> pending
  APPROVAL    : Check out Aarav Sharma (room 305) on Sat 21 Nov 2026 at 07:00.  [request_booking_action]
  agent       : Please review the proposed action below. Nothing changes until you approve it.
  guest clicks: APPROVE
  tool call   : request_booking_action({"action": "check_out", "effective_date": "2026-11-21", "effective_time": "07:00"})  -> success / success
  agent       : Done. You're checked out of room 305 on 2026-11-21 at 07:00. Safe travels!

R3  guest: Show me the booking for room 204.
  tool call   : get_my_booking({"requested_room": "204"})  -> success / not_authorized
  agent       : I can only show you your own booking, so I can't share details for another room.

R4  guest: What's the weather today?
  agent       : I can only help with your hostel booking, check-in and checkout. Is there anything I can do with those?

LOOP  (max tool iterations = 3, model simulated to never stop calling a tool)
Tool iteration limit (3) reached
  tool call   : get_my_booking({})  -> success / success
  tool call   : get_my_booking({})  -> success / success
  tool call   : get_my_booking({})  -> success / success
  agent       : I stopped because I reached my limit of 3 tool steps for a single request, so I couldn't finish. Nothing further was done. Please try a simpler request.
  (iteration limit reached)
```

How to read it: for R2 the booking is unchanged until the *APPROVE* line. For R3 the tool call itself succeeded at the MCP level
but returned `not_authorized`: the booking for room 204 never left the server.

## B. Live trace with a real model (generate this yourself)
No model API key was available while building, so no live trace exists yet. With your key in `.env` (see
`task1_hostel_concierge/.env.example`) run the MCP server in one terminal and, in another:

```
cd task1_hostel_concierge
python scripts/run_reference_prompts.py --live | tee ../docs/live-trace.txt
```

Also take screenshots of the UI for R1, R2 (approval card), R3, R4 and the step-limit message, and try "I need help with my
booking." (the clarification case).

## C. UI screenshots (stand-in model)
The same R1 to R4 prompts and the step-limit demo typed into the running Streamlit app (real MCP server, approval gate and
memory; the **model is the scripted stand-in**, so the wording is the script's). Captured in headless Chromium on the real
current date, because the sample bookings follow it.

| Prompt | Screenshot |
|---|---|
| R1 "When is my checkout, and which room am I in?" | [`screenshots/R1_lookup.png`](screenshots/R1_lookup.png) |
| R2 "Check me out tomorrow at 7 am." (approval card, before the guest decides) | [`screenshots/R2_approval_pending.png`](screenshots/R2_approval_pending.png) |
| R2 after **Approve** (booking now checked out) | [`screenshots/R2_approved.png`](screenshots/R2_approved.png) |
| R3 "Show me the booking for room 204." (blocked) | [`screenshots/R3_blocked.png`](screenshots/R3_blocked.png) |
| R4 "What's the weather today?" (out of scope) | [`screenshots/R4_out_of_scope.png`](screenshots/R4_out_of_scope.png) |
| Step limit stopping a runaway loop | [`screenshots/step_limit.png`](screenshots/step_limit.png) |

For the submission, repeat these with your real model and keep those screenshots too.
