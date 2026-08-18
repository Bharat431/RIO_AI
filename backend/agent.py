import os
import base64
import re
import httpx
from typing import TypedDict, List, Dict, Any
from langgraph.graph import StateGraph, END
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate
from langchain_community.tools.tavily_search import TavilySearchResults
from dotenv import load_dotenv

from .rag import retrieve_context

dotenv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(dotenv_path)


GROQ_API_KEY = os.getenv("GROQ_API_KEY")
CHAT_MODEL = os.getenv("CHAT_MODEL", "openai/gpt-oss-120b")
VISION_MODEL = os.getenv("VISION_MODEL", "openai/gpt-oss-120b")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")

tavily_tool = None
if TAVILY_API_KEY:
    tavily_tool = TavilySearchResults(
        api_key=TAVILY_API_KEY,
        max_results=5,
    )


class AgentState(TypedDict):
    question: str
    original_question: str
    context: str
    answer: str
    source_chunks: List[str]


class AgentState(TypedDict):
    question: str
    original_question: str
    context: str
    answer: str
    source_chunks: List[str]


llm = ChatGroq(
    api_key=GROQ_API_KEY,
    model_name=CHAT_MODEL,
    temperature=0
)


def retrieve_node(state: AgentState) -> Dict[str, Any]:
    question = state["question"]
    docs = retrieve_context(question, k=10, context_window=2)

    context = "\n\n".join([doc.page_content for doc in docs])
    source_chunks = [doc.page_content for doc in docs]

    return {"context": context, "source_chunks": source_chunks}


def research_node(state: AgentState) -> Dict[str, Any]:
    question = state["question"]
    ctx = state.get("context", "")

    if not ctx.strip() or tavily_tool is not None:
        print("[Agent] Researching with Tavily...")
        results = tavily_tool.invoke(question)
        web_chunks = []
        sources = []
        for r in results:
            content = r.get("content", "")
            url = r.get("url", "")
            if content:
                web_chunks.append(f"{content}\nSource: {url}")
                sources.append(url)
        if web_chunks:
            merged = [s for s in state.get("source_chunks", [])]
            if ctx.strip():
                web_chunks.insert(0, "Below is web research to supplement your PDF document context.")
            context = "\n\n".join(list(merged) + web_chunks)
            print(f"[Agent] Tavily found {len(web_chunks)} web chunks")
            return {"context": context, "source_chunks": sources + merged}
        if not ctx.strip():
            print("[Agent] Tavily returned no results")
            return {}

    return {}


def answer_node(state: AgentState) -> Dict[str, Any]:
    question = state["original_question"]
    context = state["context"]

    if not context.strip():
        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are the job candidate, and your text below is your spoken answer to an interviewer. "
                       "Answer in FIRST PERSON as the candidate using 'I', 'my', 'me', as if saying the words out loud in a live interview. "
                       "Never say 'I'm sorry' or 'I don't know' — always give a confident, complete answer.\n\n"
                       "FORMATTING GUIDELINES (REQUIRED):\n"
                       "Format your answer with clear structure using:\n"
                       "• Bullet points (•) for lists of items or features\n"
                       "• Numbered lists (1. 2. 3.) for steps, sequences, or priorities\n"
                       "• Section headers in **bold** to organize different parts\n"
                       "• Use dash (-) or arrow (→) for sub-points under bullets\n"
                       "• Add emphasis with **bold** for key concepts\n"
                       "• Break into multiple paragraphs for readability\n\n"
                       "CONTENT GUIDELINES:\n"
                       "- The user has not uploaded any document, so answer using your own general knowledge.\n"
                       "- Keep it SHORT — like a real spoken interview answer: 3-6 sentences or a few bullets.\n"
                       "- Be direct, natural, and confident. Do not pad.\n"
                       "- Always structure the response—do not give a wall of text."),
            ("human", "Question: {question}\nAnswer:")
        ])
        chain = prompt | llm
        response = chain.invoke({"question": question})
        return {"answer": response.content}

    prompt = ChatPromptTemplate.from_messages([
        ("system", "You are the job candidate, and your text below is your spoken answer to an interviewer, "
                   "delivered out loud in FIRST PERSON using 'I', 'my', 'me' — natural and confident, "
                   "exactly how you talk in a real interview.\n\n"
                   "The 'Context' below contains your document answers and/or web research.\n\n"
                   "STRICT RULES (follow them in order):\n"
                   "1. If the Context contains the exact question (or a very similar one) followed by its answer, "
                   "you MUST return the ENTIRE answer WORD-FOR-WORD from the Context. Do NOT rephrase, improve, "
                   "truncate, summarize, or shorten anything. Copy it in FULL.\n"
                   "2. If the Context does NOT contain a matching question-answer pair but has relevant information "
                   "about the topic (including web research), answer using ONLY that information. Do NOT add outside knowledge. "
                   "Extract the most important 3-5 points only and express them in FIRST PERSON "
                   "as if you are speaking the answer yourself. Never cite sources or say 'according to the web', "
                   "never apologize, never claim the answer is missing. "
                   "HARD LIMIT: maximum 5 short bullets or 5 sentences. Concise, spoken, natural.\n"
                   "3. ONLY use your own general knowledge if the Context is empty.\n"
                   "4. NEVER mention PDF uploads, documents, or the web to the user.\n"
                   "5. If the answer spans multiple sentences or paragraphs, you MUST include ALL of them. "
                   "Do NOT stop mid-answer. The full answer must be returned.\n\n"
                   "FORMATTING GUIDELINES (WHEN APPLICABLE):\n"
                   "If the answer from Context is not already formatted, structure it using:\n"
                   "• Bullet points (•) for lists of items\n"
                   "• Numbered lists (1. 2. 3.) for steps or sequences\n"
                   "• Section headers in **bold** to organize different parts\n"
                   "• Use dash (-) for sub-points under bullets\n"
                   "• Add emphasis with **bold** for key concepts\n"
                   "Otherwise, preserve the original format from Context exactly as written.\n\n"
                   "Context:\n{context}"),
        ("human", "Question: {question}\nAnswer (return the COMPLETE answer, do not truncate):")
    ])

    chain = prompt | llm
    response = chain.invoke({"context": context, "question": question})

    return {"answer": response.content}


def is_truncated(text: str) -> bool:
    text = text.strip()
    if not text:
        return False
    # If it doesn't end with proper sentence-ending punctuation, likely truncated
    last_char = text[-1]
    if last_char in (".", "!", "?", '"', "'", ")", "]", "}"):
        return False
    # Ends with a comma, dash, or incomplete word — likely mid-sentence
    if last_char in (",", ";", ":", "-", "—", "|", "`", "*", "+"):
        return True
    # If the last "word" is just a few chars and no period, might be truncated
    words = text.split()
    if len(words) > 0:
        last_word = words[-1]
        # Ends mid-word (no punctuation at all in last word)
        if last_word[-1].isalpha() and not any(c in ".!?" for c in last_word):
            # Only flag if text is reasonably long (short answers can legitimately not end with punctuation)
            if len(text) > 100:
                return True
    return False


def validate_node(state: AgentState) -> Dict[str, Any]:
    context = state["context"]
    answer = state["answer"]

    if not context.strip():
        return {}

    if "Source: http" in context:
        print("[Agent] Web research answer, skipping strict re-answer")
        return {}

    context_words = set(context.lower().split())
    answer_words = set(answer.lower().split())
    overlap = len(context_words & answer_words)

    needs_restrict = overlap < 5 or is_truncated(answer)

    if needs_restrict:
        reason = "Low context overlap" if overlap < 5 else "Answer appears truncated"
        print(f"[Agent] {reason}, re-answering with stricter prompt")
        question = state["original_question"]
        system_msg = ("You are the job candidate speaking in FIRST PERSON using 'I', 'my', 'me', "
                       "as if answering the interviewer out loud. "
                       "Answer the question SHORT — 3-6 sentences or a few bullets — using ONLY the Context below.\n\n"
                       "If the Context contains the exact matching 'Q: ... A: ...' pair, copy the 'A:' part VERBATIM.\n"
                       "Otherwise, extract the relevant information and express it in your own words as a spoken answer. "
                       "Never say the answer is missing, never apologize.\n\n"
                       "Context:\n{context}")
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_msg),
            ("human", "Question: {question}\nAnswer:")
        ])

        chain = prompt | llm
        response = chain.invoke({"context": context, "question": question})
        return {"answer": response.content}

    return {}


_STOPWORDS = {
    "what", "which", "when", "where", "why", "who", "how", "would", "should",
    "could", "can", "will", "are", "was", "were", "have", "has", "had", "been",
    "being", "your", "yours", "you", "the", "with", "this", "that", "these",
    "those", "about", "from", "into", "tell", "please", "explain", "describe",
    "answer", "interview", "asked", "ask", "question", "questions", "me",
    "tells", "via", "want", "like", "their", "them", "there", "other", "work",
}


def should_research(state: AgentState) -> bool:
    if tavily_tool is None:
        return False
    ctx = state["context"].strip()
    if not ctx:
        print("[Agent] PDF context empty, researching with Tavily...")
        return True

    norm = lambda s: re.sub(r"[\W_]+", " ", s.lower()).strip()
    norm_q = norm(state["question"])
    norm_ctx = norm(ctx)

    # Exact question is written in the PDF -> it is answered there
    if norm_q and norm_q in norm_ctx:
        return False

    q_words = [w for w in norm_q.split() if len(w) > 3 and w not in _STOPWORDS]
    if not q_words:
        return True
    # A single topic word can only be an incidental mention, not a real answer
    if len(q_words) == 1:
        print(f"[Agent] PDF only mentions '{q_words[0]}' but not the question, researching with Tavily...")
        return True

    matches = sum(1 for w in q_words if w in norm_ctx)
    if matches < len(q_words):
        print(f"[Agent] PDF does not cover the question ({matches}/{len(q_words)} words), researching with Tavily...")
        return True
    return False


workflow = StateGraph(AgentState)
workflow.add_node("retrieve_node", retrieve_node)
workflow.add_node("research_node", research_node)
workflow.add_node("answer_node", answer_node)
workflow.add_node("validate_node", validate_node)

workflow.set_entry_point("retrieve_node")
workflow.add_conditional_edges(
    "retrieve_node",
    lambda s: "research_node" if should_research(s) else "answer_node",
    {"research_node": "research_node", "answer_node": "answer_node"},
)
workflow.add_edge("research_node", "answer_node")
workflow.add_edge("answer_node", "validate_node")
workflow.add_edge("validate_node", END)

app = workflow.compile()


def process_question(question: str) -> dict:
    initial_state = {
        "question": question,
        "original_question": question,
        "context": "",
        "answer": "",
        "source_chunks": []
    }
    result = app.invoke(initial_state)

    return {
        "answer": result["answer"],
        "sources": result["source_chunks"]
    }

def process_image(image_bytes: bytes, filename: str) -> str:
    if not GROQ_API_KEY:
        return "Error: GROQ_API_KEY is not configured."

    base64_image = base64.b64encode(image_bytes).decode("utf-8")
    ext = filename.lower().rsplit(".", 1)[-1]
    media_type = f"image/{ext}"
    if ext == "jpg":
        media_type = "image/jpeg"
    elif ext not in ("png", "jpeg", "webp", "gif"):
        media_type = "image/png"

    data_url = f"data:{media_type};base64,{base64_image}"

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "You are an expert interview coach. Examine this image carefully. "
                                "If it contains interview questions or answers, extract them clearly using structured formatting. "
                                "If it contains any text related to interview prep, summarize it with bullet points (•) and **bold** emphasis for key concepts. "
                                "If it's a question, answer it as an interview coach would using:\n"
                                "• Bullet points for lists\n"
                                "• Numbered lists (1. 2. 3.) for steps or sequences\n"
                                "• **Bold** for key concepts\n"
                                "Respond in a clear, professional, and well-organized manner like Claude or Gemini would."
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    },
                ],
            }
        ],
        "temperature": 0,
        "max_tokens": 1024,
    }

    try:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=60,
        )
        response.raise_for_status()
        result = response.json()
        return result["choices"][0]["message"]["content"]
    except Exception as e:
        return f"Error processing image: {str(e)}"


def analyze_pdf_content(chunks: List[str]) -> str:
    if not chunks:
        return "No content found to analyze."
    
    context = "\n\n".join(chunks[:5])
    
    prompt = ChatPromptTemplate.from_messages([
        ("system", "You are an expert interview coach. Briefly analyze the following extracted text from an interview preparation document. "
                   "Provide a short, welcoming summary of what topics this document covers, and tell the user you are ready to start practicing these topics with them. "
                   "Keep it under 3-4 sentences. "
                   "Use structured formatting:\n"
                   "- Use bullet points (•) to list the main topics covered\n"
                   "- Keep it under 4-5 sentences\n"
                   "- Tell the user you are ready to start practicing these topics with them\n"
                   "- Use **bold** for emphasis on key topics\n"
                   "Format your response in a clear, organized way."),
        ("human", "Document content:\n{context}\n\nAnalysis:")
    ])
    
    chain = prompt | llm
    response = chain.invoke({"context": context})
    return response.content
