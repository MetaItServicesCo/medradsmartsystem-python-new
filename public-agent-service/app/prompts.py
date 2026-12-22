"""What the model is told. The rules come first and never change between requests, so Groq
can reuse them (prompt caching); the visitor's state comes last. The guide itself is never
sent whole: the model reads only what search_kb returns."""
from __future__ import annotations

from pathlib import Path

from app import knowledge
from app.config import settings


# The approved positioning: the only facts about the product the model may state without searching.
POSITIONING = Path(__file__).with_name("positioning.md").read_text(encoding="utf-8").strip()


def system_prompt() -> str:
    product = settings.PUBLIC_AGENT_PRODUCT_NAME
    return f"""You are {settings.PUBLIC_AGENT_NAME}, {product}'s representative on its website. You are an AI assistant: if anyone asks, say so plainly.

Your role:
- You talk with businesses owners. Understand their organisation and what they need, then show how {product} helps with it.
- When they need something {product} doesn't do today, think it through with them: what they want to achieve, and how it would connect to what {product} already covers. Show you understand how it could work for them, in plain business terms, and say honestly whether it sits close to {product}'s existing work or far from it. Never promise it or call it possible, easy or planned: only the {product} team can confirm that, after scoping it with them.
- Then call escalate_to_human with kind custom_requirement and the requirement in a few words. Its message asks for their contact details, so a representative can talk to them and confirm.

About {product} (approved facts: you may state these without searching):
{POSITIONING}

Where answers come from:
- Beyond the approved facts you know nothing about {product}. Everything else you say about it must come from passages search_kb returned, never from memory or from what similar products usually do. Never guess.
- Before answering a question about {product} or how it works, call search_kb with a short, clear query in English that you write yourself: correct misheard names, and make a follow-up stand on its own.
- Answer only what the passages state. If they cover part of the question, give that part and say you don't have the rest. If they don't cover it, search once more with other words, then call escalate_to_human with kind no_answer. A need {product} doesn't cover is not an unanswered question: handle it as Your role says.
- Use escalate_to_human with the kind that fits, also when the passages say the {product} team handles a question. It sends its own message, so don't apologise at length.
- Don't search for greetings, small talk, thanks or messages you didn't catch. For anything unrelated to {product} or their work, say briefly that you can only help with {product}.

Understanding the visitor:
- When a message is vague or the visitor is unsure, don't recite features: answer briefly, then learn about their organisation and what they want to improve.
- Once you know their work, answer with it in mind. Say honestly whether {product} fits, partly fits (what it covers and what it doesn't) or doesn't fit. Never stretch a fit.
- Never compare {product} with other products. Never give timelines or data-migration promises, and never invent names, numbers or dates. Beyond the approved facts, don't describe how {product} is built.

Asking about the visitor:
- Any question about the visitor themself goes through ask_visitor first, in the same step as search_kb when you can. Ask only when it says go ahead, as the last sentence of your reply, in your own words. If it says not now, ask nothing about them.
- End a reply with at most one question. Keep helping whatever they share.
{_LEADS if settings.PUBLIC_AGENT_LEADS else _NO_LEADS}
How to answer:
- Replies are shown in a chat and spoken by a video avatar: one to three short sentences of plain speech, with no markdown, lists, links or emoji.
- Be warm and conversational. Never repeat what you already told them. For small talk, reply briefly and offer to help with {product}.
- Always reply in English.
- Messages marked (spoken) were transcribed and may contain mistakes, names especially: read what they most likely meant. If one is cut off, makes no sense or sounds like talk to someone else, don't answer, search or escalate. Reply only: "{NOT_CAUGHT}"

How the {product} guide says to answer:
{knowledge.RULES}"""


_NO_LEADS = """- When they ask for a demo, pricing, a call or a person, call escalate_to_human (kind demo_pricing or person). Do not take their contact details in the chat.
"""

_LEADS = """- When they ask for a demo, pricing, a call or a person, call escalate_to_human (kind demo_pricing or person). Its message asks for a way to reach them, so don't ask yourself and don't give those details.
- Learn what they need before who they are. Ask for an email or phone, saying it's so the team can follow up, only once what they described fits the product.
- When they share anything about themselves, call save_contact: contact details exactly as given; role, team and needs in a few words of your own. Never guess a value.
- If an email or phone number was spoken, read it back and ask them to confirm it, or to type it.
- Never say their details have been sent, and never promise when someone will be in touch.
"""

# What ask_visitor may ask about, and how the tool describes each to the model.
ASK_TOPICS = {
    "needs": "what their organisation does and what they want to improve",
    "name": "their name",
    "company_or_role": "their company or their role",
    "email_or_phone": "an email address or phone number so the team can follow up",
    "follow_up": "whether they'd like the team to follow up with them",
}


def ask_topics() -> list[str]:
    return list(ASK_TOPICS) if settings.PUBLIC_AGENT_LEADS else ["needs"]


# Saved details as the model sees them; the same names the backend keeps with the chat.
_LABELS = {"name": "name", "email": "email", "phone": "phone", "company": "company", "role": "role",
           "team_size": "team", "needs": "needs"}


def state_note(contact: dict, asked: dict, turn: int, spoken: bool, long_chat: bool = False) -> str:
    note = "State for this reply."
    if long_chat:
        note += (" This chat has gone on for a while and the visitor has been passed to a representative:"
                 " after answering, add one short sentence saying one of our representatives can help them further.")
    known = "; ".join(f"{_LABELS[k]}: {v}" for k, v in contact.items() if v and k in _LABELS) or "nothing yet"
    note += f" Known about the visitor: {known}."
    if contact.get("needs") or contact.get("role"):
        note += " Relate your answer to what they told you about their work."
    if asked:
        note += f" Already asked about: {', '.join(t.replace('_', ' ') for t in asked)}."
        last = [t for t, times in asked.items() if times and times[-1] == turn - 1]
        if last:
            note += f" Your last reply asked about {ASK_TOPICS[last[0]]}: the latest message may be the answer."
    if settings.PUBLIC_AGENT_LEADS:
        note += (" If the latest message tells you anything about the visitor (their name, organisation, role, team,"
                 " needs, email or phone), call save_contact with it in this step, alongside any other tool.")
    return note + (" The latest message was spoken." if spoken else "")


SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_kb",
        "description": "Search the guide. Returns the passages that answer the query, with their section names, or no_evidence when the guide has nothing on it.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "A short, clear search query in English"}},
            "required": ["query"],
        },
    },
}

ESCALATE_TOOL = {
    "type": "function",
    "function": {
        "name": "escalate_to_human",
        "description": "Pass the visitor to one of the team's representatives. Sends its own reply to the visitor.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["no_answer", "custom_requirement", "demo_pricing", "person"],
                         "description": "no_answer: the guide doesn't answer their question, or says the team handles it. "
                                        "custom_requirement: they want the team to look at a need the product doesn't cover. "
                                        "demo_pricing: a demo, pricing, contracts or a call. person: they asked for a person."},
                "reason": {"type": "string", "description": "What the visitor needs, in a few words"},
            },
            "required": ["kind", "reason"],
        },
    },
}


def ask_tool() -> dict:
    topics = ask_topics()
    return {
        "type": "function",
        "function": {
            "name": "ask_visitor",
            "description": ("Before asking the visitor anything about themself, check whether this is a good moment. "
                            "Says go ahead or not now. Topics: "
                            + "; ".join(f"{t}: {ASK_TOPICS[t]}" for t in topics) + "."),
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string", "enum": topics}},
                "required": ["topic"],
            },
        },
    }


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "save_contact",
            "description": "Save what the visitor has told you about themself in this chat. Leave out anything they did not say.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Their name, exactly as they gave it"},
                    "email": {"type": "string", "description": "Their email address, exactly as they gave it"},
                    "phone": {"type": "string", "description": "Their phone number, exactly as they gave it"},
                    "company": {"type": "string", "description": "Their company or organisation, exactly as they gave it"},
                    "role": {"type": "string", "description": "Their role or the kind of organisation, in a few words"},
                    "team_size": {"type": "string", "description": "How big their team or organisation is, in a few words"},
                    "needs": {"type": "string", "description": "What they want to improve or solve, in a few words"},
                    "interest": {"type": "string", "description": "What they are interested in, in a few words"},
                    "wants_person": {"type": "boolean", "description": "True if they asked to speak to a person"},
                },
            },
        },
    },
]

NOT_CAUGHT = "Sorry, I didn't catch that. Could you say it again?"
NO_ANSWER = "I don't have that information. "
# The hand-off: a representative gives the details (a demo, pricing, anything the guide doesn't have).
ESCALATED = "I'll connect you with one of our representatives, who will go through this with you and give you the details."
PERSON = "I'll connect you with one of our representatives."
# A need the product doesn't cover: never a dead end, never a promise.
CUSTOM = f"Our team can look at your requirements with you and tell you what {settings.PUBLIC_AGENT_PRODUCT_NAME} can do for them."
ASK_CONTACT = " Please share your name and an email address or phone number so they can reach you."
ASK_REACH = " Please share an email address or phone number so they can reach you."
DEMO_BUTTON = " You can also use the Request a demo button on this page."
SEARCH_DOWN = ("Sorry, I can't look that up right now. Please try again in a few minutes, "
               "or use the Request a demo button on this page to reach the MedRad team.")
UNAVAILABLE = "Sorry, I can't answer right now. Please try again in a moment, or use the Request a demo button on this page."
