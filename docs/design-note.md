# Design note: why this is an agent, where the loop runs, how approval is enforced

**Why an agent, not a chatbot.** A chatbot maps one message to one reply from text it already has.
This system decides at run time which actions to take: for "Check me out tomorrow at 7 am" the model
chooses a tool, resolves "tomorrow" and "7 am" into arguments, reads the result and decides what to
do next (explain a refusal, ask for approval, confirm, or call another tool). It acts on a real
system through tools served over MCP, changes state, and keeps memory across turns ("and which room
am I in?"). Its path through the steps is not scripted.

**Where the loop runs.** Inside `create_agent` (`concierge/agent.py`), a LangGraph graph of
model → tools → model. The model replies; if it requests tools the application runs them via the MCP
client and feeds the results back; this repeats until the model answers. The step limit is
`ToolIterationLimitMiddleware`: when the model asks for tool round N+1, the reply is replaced by a
clear message and the loop ends (`HOSTEL_MAX_TOOL_ITERATIONS`).

**How approval is enforced in code.** `ApprovalGate` (`concierge/middleware.py`) sits between the
model's reply and the tool node. Tools named in the `HOSTEL_APPROVAL_TOOLS` config cannot reach the
tool node until a human decision arrives through a LangGraph interrupt and `Command(resume=...)`.
Impossible or unauthorized requests are refused before the guest is asked. The system prompt also
mentions approval, but nothing depends on it: a test uses a model that ignores the prompt and the
gate still pauses it. The MCP server independently re-checks identity and booking rules, so a
rejected or bypassed request cannot change data.
