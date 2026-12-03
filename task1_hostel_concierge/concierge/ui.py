"""Visual layer for the Streamlit app: one stylesheet and pure functions that return HTML.

Kept separate from app.py so it can be unit-tested. Rules for the HTML builders:
  * every value that can come from data, config or the model is escaped with html.escape;
  * markdown treats indented lines and blank lines as code/paragraph breaks, so each component is
    returned as one compact, unindented string.
"""

from __future__ import annotations

import json
import re
from datetime import date
from html import escape

from concierge.service import ToolEvent
from hostel_core.models import Booking
from hostel_core.rules import CHECK_IN, CHECK_OUT, apply_action, format_date, validate_action

# One palette, defined once. Colours that carry TEXT are tested against WCAG AA (see tests/test_ui_components.py);
# the bright "sun" colours are decorative only and never sit behind or under text.
PALETTE = {
    "ink": "#1d2433", "muted": "#5b6478", "line": "#e8ebf3", "card": "#ffffff", "page": "#f7f8fc",
    "sun1": "#ff9d3b", "sun2": "#ff5f6d", "sun3": "#8b5cf6",  # decorative
    "deep1": "#c2410c", "deep2": "#c2255c", "deep3": "#6741d9",  # surfaces that carry white text
    "ok": "#0f7a36", "ok_bg": "#e3f6ea", "warn": "#8a5a00", "warn_bg": "#fff1d1",
    "bad": "#b4233f", "bad_bg": "#fdeaee", "info": "#2f5bd7", "idle_bg": "#eceff5", "idle_fg": "#3d465a",
}
# (foreground, background, minimum ratio, what it is): normal text needs 4.5, large text 3.
CONTRAST_PAIRS = [
    ("ink", "card", 4.5, "body text"), ("muted", "card", 4.5, "secondary text"), ("muted", "idle_bg", 4.5, "secondary text on grey"),
    ("muted", "page", 4.5, "secondary text on page"),
    ("card", "deep1", 4.5, "white on gradient start (user bubble, hero)"), ("card", "deep2", 4.5, "white on gradient middle"),
    ("card", "deep3", 4.5, "white on gradient end"), ("deep1", "card", 4.5, "room number and accents on white"),
    ("ok", "ok_bg", 4.5, "OK badge"), ("warn", "warn_bg", 4.5, "REFUSED badge, notices"), ("bad", "bad_bg", 4.5, "BLOCKED/FAILED badge, errors"),
    ("idle_fg", "idle_bg", 4.5, "neutral badge"), ("card", "ok", 4.5, "white on Approve button"), ("bad", "card", 4.5, "Reject button text"),
    ("info", "card", 4.5, "links and meter labels"),
]


def _root_css() -> str:
    return ":root { " + " ".join(f"--{k.replace('_', '-')}: {v};" for k, v in PALETTE.items()) + " }"


_STYLE_TEMPLATE = """
<style>
/*ROOT*/
html, body, [class*="css"] { font-family: "Inter", -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }
.stApp { background: radial-gradient(1100px 480px at 88% -8%, #ffe6d2 0%, rgba(255,230,210,0) 60%),
                     radial-gradient(900px 500px at -10% 0%, #e7e3ff 0%, rgba(231,227,255,0) 55%), var(--page); color: var(--ink); }
#MainMenu, footer { visibility: hidden; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stAppDeployButton"], [data-testid="stDeployButton"] { display: none !important; }
[data-testid="stMainBlockContainer"] { max-width: 1560px; padding: .6rem 1.6rem .5rem; }
[data-testid="stSidebar"] { background: #fff; border-right: 1px solid var(--line); }
[data-testid="stSidebar"] h3 { font-size: .74rem; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); margin-top: .8rem; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
button:focus-visible, textarea:focus-visible, [role="combobox"]:focus-visible { outline: 3px solid var(--deep3) !important; outline-offset: 2px; }

/* ---------- header: one slim row ---------- */
.hero { background: linear-gradient(110deg, var(--deep1) 0%, var(--deep2) 55%, var(--deep3) 100%); color: #fff; border-radius: 20px;
  padding: 14px 20px; margin-bottom: 12px; display: flex; flex-wrap: wrap; gap: 12px 18px; align-items: center; justify-content: space-between;
  box-shadow: 0 18px 38px -22px rgba(194,37,92,.7); }
.brand-block { display: flex; align-items: center; gap: 12px; }
.logo { width: 42px; height: 42px; border-radius: 13px; background: radial-gradient(circle at 35% 35%, #ffe08a, var(--sun1)); display: flex;
  align-items: center; justify-content: center; font-size: 1.35rem; box-shadow: 0 0 0 4px rgba(255,255,255,.22); }
.hero .brand { font-size: 1.2rem; font-weight: 800; letter-spacing: -.02em; line-height: 1.15; }
.hero .tag { font-size: .76rem; opacity: .95; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { background: rgba(0,0,0,.2); border: 1px solid rgba(255,255,255,.4); border-radius: 999px; padding: 5px 12px;
  font-size: .78rem; font-weight: 600; white-space: nowrap; }
.chip b { font-weight: 800; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 7px; background: #fff; }
.dot-ok { background: #7dffa8; box-shadow: 0 0 0 3px rgba(125,255,168,.3); } .dot-bad { background: #ff9aa9; box-shadow: 0 0 0 3px rgba(255,154,169,.35); }
.dot-warn { background: #ffe39a; box-shadow: 0 0 0 3px rgba(255,227,154,.35); }

/* ---------- cards ---------- */
.card { background: var(--card); border: 1px solid var(--line); border-radius: 22px; padding: 18px 20px;
  box-shadow: 0 12px 32px -24px rgba(29,36,51,.4); margin-bottom: 16px; }
.eyebrow { font-size: .7rem; letter-spacing: .12em; text-transform: uppercase; color: var(--muted); font-weight: 700; }
.card-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.pill { display: inline-block; padding: 3px 11px; border-radius: 999px; font-size: .76rem; font-weight: 700; }
.pill-in { background: var(--ok-bg); color: var(--ok); } .pill-booked { background: var(--warn-bg); color: var(--warn); }
.pill-out { background: var(--idle-bg); color: var(--idle-fg); }
.room { display: flex; align-items: baseline; gap: 10px; }
.room .num { font-size: 3.1rem; font-weight: 800; letter-spacing: -.04em; line-height: 1; color: var(--deep1); }
.room .lbl { color: var(--muted); font-weight: 600; }
.guest { margin: 6px 0 12px; font-weight: 600; } .guest code { color: var(--muted); background: var(--idle-bg); padding: 1px 7px; border-radius: 6px; font-size: .8rem; }
.sec { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }

/* stay journey */
.steps { display: flex; align-items: center; margin: 12px 0 6px; }
.step { display: flex; flex-direction: column; align-items: center; gap: 5px; font-size: .7rem; font-weight: 700; color: var(--muted); width: 72px; text-align: center; }
.step .c { width: 26px; height: 26px; border-radius: 50%; background: var(--idle-bg); color: var(--idle-fg); display: flex; align-items: center; justify-content: center; font-size: .78rem; }
.step.done .c { background: var(--ok); color: #fff; } .step.done { color: var(--ok); }
.step.now .c { background: linear-gradient(120deg, var(--deep1), var(--deep2)); color: #fff; box-shadow: 0 0 0 5px rgba(194,65,12,.16); } .step.now { color: var(--ink); }
.step-line { flex: 1; height: 3px; background: var(--idle-bg); border-radius: 3px; margin-bottom: 20px; } .step-line.done { background: var(--ok); }
.dates { display: flex; justify-content: space-between; margin-top: 12px; font-size: .82rem; color: var(--muted); }
.dates b { color: var(--ink); } .dates .r { text-align: right; }
.meta { margin-top: 8px; font-size: .8rem; color: var(--muted); }

/* what can I do */
.can-row { display: flex; gap: 10px; align-items: flex-start; padding: 8px 0; border-top: 1px solid var(--line); font-size: .84rem; }
.can-row:first-of-type { border-top: 0; }
.can-ic { width: 22px; height: 22px; border-radius: 50%; flex: none; display: flex; align-items: center; justify-content: center; font-size: .72rem; font-weight: 800; }
.can-yes .can-ic { background: var(--ok-bg); color: var(--ok); } .can-no .can-ic { background: var(--idle-bg); color: var(--idle-fg); }
.can-row b { display: block; } .can-row span.why { color: var(--muted); font-size: .78rem; }

/* ---------- welcome ---------- */
.welcome { display: flex; align-items: center; gap: 18px; padding: 4px 2px 12px; }
.sun { width: 54px; height: 54px; flex: none; border-radius: 50%; background: radial-gradient(circle at 35% 35%, #ffd36b, #ff8a3c);
  box-shadow: 0 0 0 8px rgba(255,157,59,.18), 0 0 0 18px rgba(255,157,59,.09); margin: 10px 14px 10px 10px; }
.welcome h2 { margin: 0; font-size: 1.75rem; letter-spacing: -.02em; }
.welcome p { color: var(--muted); margin: 6px 0 0; }
.cap { font-size: .74rem; color: var(--muted); font-weight: 600; margin: -4px 0 10px 6px; }

/* ---------- two-column layout: CHAT | side panel ---------- */
/* Fixed-width side panel + flexible chat column, so the pinned chat input can be given exactly the chat column's width
   (it sits between the sidebar and the side panel instead of running under the panel). */
@media (min-width: 901px) {
  [data-testid="stHorizontalBlock"]:has(.st-key-side) { gap: 16px !important; flex-wrap: nowrap !important; }
  [data-testid="stHorizontalBlock"]:has(.st-key-side) > [data-testid="stColumn"]:nth-child(1) { flex: 1 1 0 !important; width: auto !important; min-width: 0 !important; }
  [data-testid="stHorizontalBlock"]:has(.st-key-side) > [data-testid="stColumn"]:nth-child(2) { flex: 0 0 340px !important; width: 340px !important; min-width: 0 !important; }
  [data-testid="stBottomBlockContainer"] { max-width: 1560px; padding-left: 1.6rem; padding-right: calc(1.6rem + 340px + 16px); }
}

/* smaller laptop windows: keep the header on one line (the date is also shown above the chat) so the layout below keeps its height budget */
@media (min-width: 901px) and (max-width: 1400px) {
  .hero .chips { flex-wrap: nowrap; gap: 6px; }
  .hero .chip { white-space: nowrap; font-size: .74rem; padding: 4px 10px; }
  .hero .chip:nth-child(3) { display: none; }
}

/* ---------- chat ---------- */
/* The history box fits the window (no page scrolling) and stays pinned to the NEWEST message with pure CSS:
   a column-reverse scroller keeps scrollTop at its bottom edge as messages are added, so no script is needed.
   Its single child (.st-key-chatflow) is pushed to the top when the content is short (the welcome screen). */
.st-key-chatbox { height: calc(100vh - 310px) !important; height: calc(100dvh - 310px) !important; min-height: 330px; }
.st-key-chatbox_short { height: calc(100vh - 570px) !important; height: calc(100dvh - 570px) !important; min-height: 170px; }
.st-key-chatbox, .st-key-chatbox_short { display: flex !important; flex-direction: column-reverse !important; justify-content: flex-start !important; align-items: stretch !important; flex: 0 0 auto !important; scroll-behavior: smooth; }
.st-key-chatbox > *, .st-key-chatbox_short > * { flex: 0 0 auto !important; min-height: min-content; margin-bottom: auto; width: 100%; }
.st-key-chatflow { flex: 0 0 auto !important; min-height: min-content; }
/* Streamlit wraps the box in a div that keeps the original pixel height; let it follow the box so nothing overlaps */
[data-testid="stLayoutWrapper"]:has(> .st-key-chatbox), [data-testid="stLayoutWrapper"]:has(> .st-key-chatbox_short) { height: auto !important; min-height: 0 !important; flex: 0 0 auto !important; }
.chat { display: flex; flex-direction: column; gap: 16px; padding: 4px 2px 10px; }
.divider { display: flex; align-items: center; gap: 12px; color: var(--muted); font-size: .7rem; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; margin: 4px 0; }
.divider::before, .divider::after { content: ""; flex: 1; height: 1px; background: var(--line); }
.msg { display: flex; gap: 10px; align-items: flex-end; }
.msg.user { flex-direction: row-reverse; }
.avatar { width: 34px; height: 34px; border-radius: 50%; flex: none; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: .9rem; }
.msg.assistant .avatar { background: radial-gradient(circle at 35% 35%, #ffd36b, #ff8a3c); box-shadow: 0 0 0 4px rgba(255,157,59,.15); }
.msg.user .avatar { background: linear-gradient(135deg, var(--deep3), var(--info)); color: #fff; }
.stack { display: flex; flex-direction: column; gap: 6px; max-width: 78%; min-width: 0; }
.msg.user .stack { align-items: flex-end; }
.bubble { padding: 11px 15px; border-radius: 18px; line-height: 1.55; font-size: .95rem; word-wrap: break-word; overflow-wrap: anywhere;
  box-shadow: 0 10px 24px -20px rgba(29,36,51,.65); }
.msg.assistant .bubble { background: #fff; border: 1px solid var(--line); border-bottom-left-radius: 6px; }
.msg.user .bubble { background: linear-gradient(120deg, var(--deep1), var(--deep2)); color: #fff; border-bottom-right-radius: 6px; }
.bubble code { background: rgba(29,36,51,.08); padding: 1px 6px; border-radius: 6px; font-size: .85em; }
.msg.user .bubble code { background: rgba(255,255,255,.22); }
.bubble ul { margin: 6px 0 2px; padding-left: 20px; } .bubble li { margin: 2px 0; }
.msg.assistant .bubble.error { background: var(--bad-bg); border: 1px solid #f2b8c3; color: var(--bad); }
.msg.assistant .bubble.limit { background: var(--warn-bg); border: 1px solid #ecce8c; color: var(--warn); }
.bubble .tag { display: block; font-weight: 800; font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; margin-bottom: 3px; }
.meta-line { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: .7rem; color: var(--muted); padding: 0 4px; }
.msg.user .meta-line { justify-content: flex-end; }
.tchip { font-size: .66rem; font-weight: 700; padding: 2px 9px; border-radius: 999px; border: 1px solid transparent; }
.tc-ok { background: var(--ok-bg); color: var(--ok); } .tc-block, .tc-bad { background: var(--bad-bg); color: var(--bad); }
.tc-warn { background: var(--warn-bg); color: var(--warn); } .tc-idle { background: var(--idle-bg); color: var(--idle-fg); }
.notice { align-self: center; font-size: .8rem; font-weight: 600; padding: 5px 14px; border-radius: 999px; }
.notice.approved { background: var(--ok-bg); color: var(--ok); } .notice.rejected { background: var(--idle-bg); color: var(--idle-fg); }
.typing .bubble { display: flex; gap: 5px; padding: 15px 17px; }
.typing .d { width: 8px; height: 8px; border-radius: 50%; background: #98a1b5; animation: blink 1.2s infinite ease-in-out; }
.typing .d:nth-child(2) { animation-delay: .15s; } .typing .d:nth-child(3) { animation-delay: .3s; }
@keyframes blink { 0%, 80%, 100% { opacity: .35; transform: translateY(0); } 40% { opacity: 1; transform: translateY(-3px); } }
[data-testid="stChatInput"] { border-radius: 18px; box-shadow: 0 14px 34px -22px rgba(29,36,51,.55); }
/* the input's focus indicator is the ring on its rounded container (below); the global 3px textarea outline would draw a square inside it */
[data-testid="stChatInput"] textarea:focus-visible, [data-testid="stChatInput"] textarea:focus { outline: none !important; }
[data-testid="stChatInput"] div { border-color: transparent !important; }
[data-testid="stChatInput"] [data-baseweb="textarea"], [data-testid="stChatInput"] [data-baseweb="base-input"], [data-testid="stChatInput"] textarea { border-color: transparent !important; box-shadow: none !important; }
[data-testid="stChatInput"]:focus-within { box-shadow: 0 0 0 2px rgba(255,255,255,.9), 0 0 0 4px rgba(124,58,237,.5), 0 14px 34px -22px rgba(103,65,217,.7); }
.st-key-examples button, .st-key-suggest button { background: #fff; border: 1px solid var(--line); border-radius: 14px; color: var(--ink);
  font-weight: 600; text-align: left; justify-content: flex-start; padding: 10px 14px; transition: all .15s; }
.st-key-suggest button { border-radius: 999px; font-size: .82rem; padding: 6px 14px; justify-content: center; text-align: center; }
.st-key-examples button:hover, .st-key-suggest button:hover { border-color: var(--deep2); color: var(--deep2); transform: translateY(-1px); box-shadow: 0 10px 20px -16px rgba(194,37,92,.8); }
.st-key-chatbox, .st-key-chatbox_short { background: rgba(255,255,255,.6); border: 1px solid var(--line); border-radius: 22px; padding: 6px 14px; }
/* The side panel is one surface that runs from under the header to the bottom of the window. Its wrapper is kept only 40px tall in the
   page flow, so the chat column alone decides the row height and the page itself does not scroll (the chat input only spans the chat column). */
@media (min-width: 901px) { [data-testid="stLayoutWrapper"]:has(> .st-key-side) { height: 40px !important; min-height: 0 !important; overflow: visible !important; } }
.st-key-side { position: relative; height: calc(100vh - 124px) !important; height: calc(100dvh - 124px) !important; flex: 0 0 auto !important; z-index: 1000;
  overflow-y: auto; scrollbar-width: thin; background: rgba(255,255,255,.6); border: 1px solid var(--line); border-radius: 22px; padding: 12px 14px; }
.st-key-side .card { margin-bottom: 12px; padding: 14px 18px; }
.st-key-side .room .num { font-size: 2.3rem; }
.st-key-side .evt-name { font-size: .8rem; }

/* ---------- approval ---------- */
.st-key-approval { background: linear-gradient(180deg, #fffaf0, #fff); border: 2px solid #f0b44c !important; border-radius: 22px;
  box-shadow: 0 0 0 6px rgba(240,180,76,.2), 0 18px 36px -24px rgba(138,90,0,.7); }
.ap-title { display: flex; align-items: center; gap: 8px; font-weight: 800; font-size: 1.02rem; color: var(--warn); }
.ap-text { font-size: 1.12rem; font-weight: 700; margin: 8px 0 10px; }
.ap-facts { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.fact { background: var(--warn-bg); color: var(--warn); border-radius: 10px; padding: 5px 10px; font-size: .8rem; font-weight: 600; }
.fact span { font-weight: 500; }
.diff { background: #fff; border: 1px solid #f3dca8; border-radius: 14px; padding: 6px 12px; margin-bottom: 8px; }
.diff-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 6px 0; font-size: .86rem; border-top: 1px solid #fbefd0; }
.diff-row:first-child { border-top: 0; } .diff-row .k { width: 72px; color: var(--muted); font-weight: 600; }
.diff-row .from { color: var(--muted); text-decoration: line-through; } .diff-row .to { color: var(--ok); font-weight: 700; }
.ap-note { color: var(--muted); font-size: .8rem; margin: 2px 0 8px; }
.st-key-approve_btn button { background: var(--ok); border-color: var(--ok); color: #fff; font-weight: 700; border-radius: 12px; }
.st-key-approve_btn button:hover { filter: brightness(1.1); color: #fff; border-color: var(--ok); }
.st-key-reject_btn button { background: #fff; border: 1.5px solid var(--bad); color: var(--bad); font-weight: 700; border-radius: 12px; }
.st-key-reject_btn button:hover { background: var(--bad-bg); color: var(--bad); border-color: var(--bad); }

/* ---------- agent activity ---------- */
.evt { display: flex; gap: 10px; border: 1px solid var(--line); border-left-width: 5px; border-radius: 14px; padding: 10px 12px; margin: 10px 0; background: #fff; }
.evt-ok { border-left-color: var(--ok); } .evt-block { border-left-color: var(--bad); } .evt-warn { border-left-color: #d98e04; }
.evt-bad { border-left-color: var(--bad); } .evt-idle { border-left-color: #8b94a8; }
.evt-n { width: 22px; height: 22px; border-radius: 50%; background: var(--idle-bg); color: var(--idle-fg); font-size: .7rem; font-weight: 800;
  display: flex; align-items: center; justify-content: center; flex: none; margin-top: 1px; }
.evt-body { flex: 1; min-width: 0; }
.evt-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 4px 8px; }
.evt-name { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 700; font-size: .84rem; overflow-wrap: normal; word-break: keep-all; }
.badge { font-size: .66rem; font-weight: 800; letter-spacing: .06em; padding: 2px 8px; border-radius: 999px; }
.b-ok { background: var(--ok-bg); color: var(--ok); } .b-block { background: var(--bad-bg); color: var(--bad); }
.b-warn { background: var(--warn-bg); color: var(--warn); } .b-bad { background: var(--bad-bg); color: var(--bad); }
.b-idle { background: var(--idle-bg); color: var(--idle-fg); }
.evt-args { margin-top: 4px; font-family: ui-monospace, Menlo, monospace; font-size: .72rem; color: var(--muted); overflow-wrap: anywhere; }
.evt-msg { margin-top: 6px; font-size: .85rem; }
.empty { text-align: center; color: var(--muted); padding: 14px 6px; font-size: .88rem; }
.meter-top { display: flex; justify-content: space-between; font-size: .8rem; color: var(--muted); font-weight: 600; }
.meter-bar { height: 8px; border-radius: 999px; background: var(--idle-bg); overflow: hidden; margin-top: 6px; }
.meter-fill { height: 100%; border-radius: 999px; background: var(--info); } .meter-fill.hit { background: var(--bad); }
.guards { margin: 10px 0 0; padding: 0; list-style: none; display: flex; flex-wrap: wrap; gap: 5px; font-size: .68rem; color: var(--idle-fg); }
.guards li { background: var(--idle-bg); border-radius: 999px; padding: 2px 8px; } .guards li::before { content: "✓"; color: var(--ok); font-weight: 800; margin-right: 6px; }

/* ---------- small screens ---------- */
@media (max-width: 900px) {
  [data-testid="stMainBlockContainer"] { padding-left: 1rem; padding-right: 1rem; }
  .st-key-side { position: static; height: auto !important; min-height: 0; margin-bottom: 0; overflow: visible; z-index: auto; }
  /* narrow screens: side panel first, chat and approval last (the page opens scrolled to the newest content) */
  [data-testid="stHorizontalBlock"]:has(.st-key-side) { flex-direction: column !important; }
  [data-testid="stHorizontalBlock"]:has(.st-key-side) > [data-testid="stColumn"] { width: 100% !important; flex: 0 0 auto !important; }
  [data-testid="stHorizontalBlock"]:has(.st-key-side) > [data-testid="stColumn"]:nth-child(2) { order: 1; }
  [data-testid="stHorizontalBlock"]:has(.st-key-side) > [data-testid="stColumn"]:nth-child(1) { order: 2; }
  .st-key-chatbox { height: calc(100dvh - 300px) !important; min-height: 320px; }
  .st-key-chatbox_short { height: calc(100dvh - 560px) !important; min-height: 170px; }
  .stack { max-width: 86%; }
}
@media (max-width: 600px) {
  .hero { padding: 12px 14px; border-radius: 16px; } .hero .tag { display: none; }
  .chip { font-size: .72rem; padding: 4px 10px; }
  .room .num { font-size: 2.5rem; } .welcome h2 { font-size: 1.4rem; } .sun { width: 40px; height: 40px; margin: 6px 10px; }
  .stack { max-width: 92%; } .bubble { font-size: .92rem; padding: 10px 13px; } .avatar { width: 28px; height: 28px; font-size: .8rem; }
  .step { width: 64px; } .card { padding: 15px 16px; border-radius: 18px; }
}
@media (prefers-reduced-motion: reduce) {
  .typing .d { animation: none; opacity: .8; }
  .st-key-examples button, .st-key-suggest button { transition: none; transform: none !important; }
  * { scroll-behavior: auto !important; }
}
</style>
"""
STYLES = _STYLE_TEMPLATE.replace("/*ROOT*/", _root_css())


# ------------------------------------------------------------------ header


def hero(guest_id: str, room: str, today: date, model_label: str, mcp_online: bool | None, key_ok: bool) -> str:
    mcp = {True: ("dot-ok", "MCP server online"), False: ("dot-bad", "MCP server offline"), None: ("dot-warn", "MCP server unknown")}[mcp_online]
    model_dot = "dot-ok" if key_ok else "dot-warn"
    model_text = escape(model_label) + ("" if key_ok else " · no API key")
    return (
        '<div class="hero" role="banner"><div class="brand-block"><div class="logo" aria-hidden="true">🌅</div>'
        '<div><div class="brand">Sunrise Hostel</div><div class="tag">Concierge · fictional demo data</div></div></div>'
        '<div class="chips">'
        f'<span class="chip">Guest <b>{escape(guest_id)}</b></span>'
        f'<span class="chip">Room <b>{escape(room)}</b></span>'
        f'<span class="chip">{escape(format_date(today))}</span>'
        f'<span class="chip"><span class="dot {mcp[0]}"></span>{mcp[1]}</span>'
        f'<span class="chip"><span class="dot {model_dot}"></span><b>{model_text}</b></span>'
        "</div></div>"
    )


def welcome(first_name: str) -> str:
    return (
        '<div class="welcome"><div class="sun"></div><div>'
        f"<h2>Hi {escape(first_name)} 👋</h2>"
        "<p>I can look up your booking and help you check in or out. Anything that changes your booking "
        "needs your approval first.</p></div></div>"
    )


# ------------------------------------------------------------------ stay card


_STATUS_PILL = {"checked-in": "pill-in", "booked": "pill-booked", "checked-out": "pill-out"}
_JOURNEY = [("booked", "Booked"), ("checked-in", "Checked in"), ("checked-out", "Checked out")]


def journey(status: str) -> str:
    """Three-step indicator of where the booking is in its life."""
    current = [key for key, _ in _JOURNEY].index(status)
    parts = []
    for index, (_, label) in enumerate(_JOURNEY):
        state = "done" if index < current or (status == "checked-out" and index == current) else "now" if index == current else ""
        css = f"step {state}" if state else "step"
        current_attr = ' aria-current="step"' if state == "now" or (status == "checked-out" and index == current) else ""
        parts.append(f'<div class="{css}"{current_attr}><div class="c" aria-hidden="true">{"✓" if state == "done" else index + 1}</div>{escape(label)}</div>')
        if index < len(_JOURNEY) - 1:
            parts.append(f'<div class="{"step-line done" if index < current else "step-line"}"></div>')
    return f'<div class="steps" role="list" aria-label="Booking progress">{"".join(parts)}</div>'


def can_do(booking: Booking, today: date) -> str:
    """What the guest can ask for right now, from the same rules the server enforces."""
    rows = []
    for action, label in ((CHECK_IN, "Check in"), (CHECK_OUT, "Check out")):
        verdict = validate_action(booking, action, None, None, today)
        icon, css = ("✓", "can-yes") if verdict.ok else ("–", "can-no")
        detail = "Available now. I'll ask you to approve first." if verdict.ok else verdict.message
        rows.append(f'<div class="can-row {css}"><div class="can-ic">{icon}</div><div><b>{label}</b><span class="why">{escape(detail)}</span></div></div>')
    return "".join(rows)


def stay_card(booking: Booking, today: date) -> str:
    nights = max((booking.checkout_date - booking.check_in_date).days, 1)
    elapsed = (today - booking.check_in_date).days
    checkout = escape(format_date(booking.checkout_date)) + (f" · {escape(booking.checkout_time)}" if booking.checkout_time else "")
    checkin = escape(format_date(booking.check_in_date)) + (f" · {escape(booking.checkin_time)}" if booking.checkin_time else "")
    if booking.status == "checked-in":
        note = f"{nights} nights · day {min(max(elapsed + 1, 1), nights)} of {nights}"
    elif booking.status == "booked":
        note = f"{nights} nights · arriving {escape(format_date(booking.check_in_date))}"
    else:
        note = f"{nights} nights · stay complete"
    return (
        '<div class="card">'
        '<div class="card-top"><span class="eyebrow">Your stay</span>'
        f'<span class="pill {_STATUS_PILL[booking.status]}">{escape(booking.status)}</span></div>'
        f'<div class="room"><span class="num">{escape(booking.room)}</span><span class="lbl">Room</span></div>'
        f'<div class="guest">{escape(booking.name)} · <code>{escape(booking.guest_id)}</code></div>'
        f"{journey(booking.status)}"
        f'<div class="dates"><div><b>Check-in</b><br>{checkin}</div><div class="r"><b>Checkout</b><br>{checkout}</div></div>'
        f'<div class="meta">{note}</div>'
        '<div class="sec"><div class="eyebrow" style="margin-bottom:6px">What I can do right now</div>'
        f"{can_do(booking, today)}</div></div>"
    )


def unavailable_card(message: str) -> str:
    return f'<div class="card"><div class="eyebrow">Your stay</div><div class="empty">{escape(message)}</div></div>'


# ------------------------------------------------------------------ agent activity


def classify(event: ToolEvent) -> tuple[str, str, str]:
    """(card class, badge class, badge label) for a tool call."""
    outcome = event.outcome
    if outcome == "success":
        return "evt-ok", "b-ok", "OK"
    if outcome == "not_authorized":
        return "evt-block", "b-block", "BLOCKED"
    if outcome in {"invalid_state", "invalid_action", "invalid_request", "not_found"}:
        return "evt-warn", "b-warn", "REFUSED"
    if event.status == "error" and "reject" in event.result.lower():
        return "evt-idle", "b-idle", "REJECTED"
    if event.status == "error":
        return "evt-bad", "b-bad", "FAILED"
    return "evt-idle", "b-idle", "PENDING"


def _message_of(result: str) -> str:
    try:
        data = json.loads(result)
        if isinstance(data, dict) and data.get("message"):
            return str(data["message"])
    except (TypeError, ValueError):
        pass
    one_line = " ".join(result.split())
    return one_line[:180] + ("…" if len(one_line) > 180 else "")


def activity_cards(events: list[ToolEvent]) -> str:
    if not events:
        return '<div class="empty">No tool calls yet.<br>When the agent looks something up, it shows here.</div>'
    cards = []
    for number, event in enumerate(events, start=1):
        card, badge, label = classify(event)
        args = ", ".join(f"{k}={json.dumps(v)}" for k, v in event.args.items()) or "no arguments"
        cards.append(
            f'<div class="evt {card}"><div class="evt-n">{number}</div><div class="evt-body">'
            f'<div class="evt-head"><span class="evt-name">{escape(event.name)}</span><span class="badge {badge}">{label}</span></div>'
            f'<div class="evt-args">{escape(args)}</div><div class="evt-msg">{escape(_message_of(event.result))}</div></div></div>'
        )
    return "".join(cards)


def step_meter(used: int, limit: int, limit_reached: bool) -> str:
    shown = min(used, limit)
    percent = round(shown / limit * 100) if limit else 0
    hit = " hit" if limit_reached else ""
    return (
        f'<div class="meter"><div class="meter-top"><span>Tool steps in the last request</span>'
        f'<span>{shown} of {limit}</span></div><div class="meter-bar" role="progressbar" aria-label="Tool steps used" aria-valuemin="0" aria-valuemax="{limit}" aria-valuenow="{shown}"><div class="meter-fill{hit}" style="width:{percent}%"></div></div></div>'
    )


def guards(approval_tools: list[str], limit: int) -> str:
    items = [
        f"Approval: <b>{escape(', '.join(approval_tools))}</b>",
        f"Step limit: <b>{limit}</b>",
        "Identity from the session",
    ]
    return '<ul class="guards">' + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


# ------------------------------------------------------------------ approval


def approval_diff(booking: Booking, args: dict, today: date) -> str:
    """Before -> after preview of what approving would do, computed with the real booking rules."""
    verdict = validate_action(booking, args.get("action"), args.get("effective_date"), args.get("effective_time"), today)
    if not verdict.ok:
        return ""
    after = apply_action(booking, verdict)
    rows = [("Status", booking.status, after.status)]
    old_checkout = format_date(booking.checkout_date) + (f" {booking.checkout_time}" if booking.checkout_time else "")
    new_checkout = format_date(after.checkout_date) + (f" {after.checkout_time}" if after.checkout_time else "")
    if old_checkout != new_checkout:
        rows.append(("Checkout", old_checkout, new_checkout))
    if after.checkin_time != booking.checkin_time:
        rows.append(("Check-in", booking.checkin_time or "not recorded", after.checkin_time or "today"))
    body = "".join(
        f'<div class="diff-row"><span class="k">{escape(k)}</span><span class="from">{escape(a)}</span><span>→</span><span class="to">{escape(b)}</span></div>'
        for k, a, b in rows
    )
    return f'<div class="diff">{body}</div>'


def approval_header(description: str, args: dict, booking: Booking | None = None, today: date | None = None) -> str:
    action = {"check_in": "Check in", "check_out": "Check out"}.get(str(args.get("action")), str(args.get("action", "Change booking")))
    facts = [("Action", action)]
    if args.get("effective_date"):
        facts.append(("Date", str(args["effective_date"])))
    if args.get("effective_time"):
        facts.append(("Time", str(args["effective_time"])))
    chips = "".join(f'<span class="fact"><span>{escape(k)}</span> {escape(v)}</span>' for k, v in facts)
    diff = approval_diff(booking, args, today) if booking and today else ""
    return (
        '<div class="ap-title">✋ Approval needed</div>'
        f'<div class="ap-text">{escape(description)}</div><div class="ap-facts">{chips}</div>{diff}'
        '<div class="ap-note">Nothing changes until you approve. Rejecting leaves your booking exactly as it is.</div>'
    )


# ------------------------------------------------------------------ chat


_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def prettify_dates(text: str) -> str:
    """Show ISO dates the way the rest of the page does ("Sun 22 Nov 2026"). Invalid dates are left alone."""

    def swap(match: re.Match) -> str:
        try:
            return format_date(date(int(match[1]), int(match[2]), int(match[3])))
        except ValueError:
            return match[0]

    return _ISO_DATE.sub(swap, text)


def render_text(text: str, pretty_dates: bool = False) -> str:
    """A safe subset of markdown for chat bubbles: **bold**, `code`, '-' bullets, line breaks.

    The text is HTML-escaped FIRST, so anything a model or guest writes can never become markup.
    pretty_dates only reformats date words for display (used for the concierge's replies, never for what the guest typed).
    """

    def inline(line: str) -> str:
        line = escape(line)
        if pretty_dates:
            line = prettify_dates(line)
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", line)

    out: list[str] = []
    bullets: list[str] = []

    def flush() -> None:
        if bullets:
            out.append("<ul>" + "".join(f"<li>{item}</li>" for item in bullets) + "</ul>")
            bullets.clear()

    for line in text.strip().splitlines():
        match = re.match(r"\s*[-*•]\s+(.*)", line)
        if match:
            bullets.append(inline(match.group(1)))
            continue
        flush()
        out.append(inline(line) + ("<br>" if line.strip() else ""))
    flush()
    html = "".join(out)
    return re.sub(r"(<br>)+$", "", html)


def chat_divider(label: str) -> str:
    return f'<div class="divider">{escape(label)}</div>'


_TOOL_LABELS = {"get_my_booking": "Booking lookup"}


def _tool_label(event: ToolEvent) -> str:
    if event.name == "request_booking_action":
        return {"check_in": "Check-in request", "check_out": "Check-out request"}.get(str(event.args.get("action")), "Booking change")
    return _TOOL_LABELS.get(event.name, event.name)


def tool_chips(events: list[ToolEvent]) -> str:
    """Small chips under a reply showing which tools ran and how each one ended."""
    chips = []
    for event in events:
        _, badge, label = classify(event)
        chips.append(f'<span class="tchip tc-{badge[2:]}">{escape(_tool_label(event))} · {label}</span>')
    return "".join(chips)


def message(role: str, text: str, time: str = "", kind: str = "normal", events: list[ToolEvent] | None = None,
            user_initial: str = "G") -> str:
    """One chat message. role is 'user' or 'assistant'; kind is 'normal', 'error' or 'limit'."""
    avatar = escape(user_initial[:1].upper()) if role == "user" else "🌅"
    speaker = "You" if role == "user" else "Concierge"
    tag = {"error": "Something went wrong", "limit": "Step limit reached"}.get(kind, "")
    css = "bubble" + (f" {kind}" if kind in ("error", "limit") else "")
    tag_html = f'<span class="tag">{tag}</span>' if tag else ""
    meta_parts = ([f"<span>{escape(time)}</span>"] if time else []) + ([tool_chips(events)] if events else [])
    meta = f'<div class="meta-line">{"".join(meta_parts)}</div>' if meta_parts else ""
    return (
        f'<div class="msg {role}"><div class="avatar" aria-hidden="true">{avatar}</div>'
        f'<div class="stack"><div class="{css}"><span class="sr">{speaker}: </span>{tag_html}{render_text(text, pretty_dates=role == "assistant")}</div>{meta}</div></div>'
    )


def notice(text: str, kind: str = "approved") -> str:
    """A centred status line in the conversation, e.g. the guest's approve/reject decision."""
    icon = "✅" if kind == "approved" else "✖"
    return f'<div class="notice {escape(kind)}" role="status">{icon} {escape(text)}</div>'


def typing_indicator() -> str:
    return '<div class="chat" role="status" aria-label="The concierge is typing"><div class="msg assistant typing"><div class="avatar" aria-hidden="true">🌅</div><div class="stack"><div class="bubble"><span class="d"></span><span class="d"></span><span class="d"></span></div></div></div></div>'


def chat(items: list[str]) -> str:
    return f'<div class="chat" role="log" aria-live="polite" aria-label="Conversation">{"".join(items)}</div>'


def suggestions(booking: Booking | None, today: date) -> list[tuple[str, str]]:
    """Follow-up prompts that make sense for the booking's current state: (button label, prompt)."""
    if booking is None:
        return [("📅 My booking", "Show me my booking.")]
    picks: list[tuple[str, str]] = [("📅 My checkout", "When is my checkout, and which room am I in?")]
    if validate_action(booking, CHECK_OUT, None, None, today).ok:
        picks.append(("🧳 Check me out tomorrow", "Check me out tomorrow at 7 am."))
    if validate_action(booking, CHECK_IN, None, None, today).ok:
        picks.append(("🔑 Check me in", "I want to check in."))
    picks.append(("🔒 Try another room", "Show me the booking for room 204."))
    return picks
