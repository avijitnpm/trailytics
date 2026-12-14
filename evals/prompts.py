"""Prompt versions for Trailytics lifecycle evaluation (v1 baseline vs. v2 grounded)."""

PROMPT_V1_BASELINE = (
    "Answer the following technical question briefly in one plain paragraph. "
    "Do not use bullet points, headings, or citations.\n\n"
    "Question: {question}"
)

PROMPT_V2_GROUNDED = (
    "You are a senior systems & AI engineer. Answer the question using ONLY the verified "
    "context documents provided below.\n"
    "Formatting requirements (strictly required):\n"
    "1. Start with a `**Summary**` line.\n"
    "2. Provide 2 to 4 concise bullet points (`- ...`) covering the key technical mechanisms.\n"
    "3. Cite the supporting document ID in brackets (e.g., `[doc_otel_context]`) on every bullet.\n"
    "4. Preserve exact technical terms from the context documents.\n\n"
    "Context Documents:\n{context}\n\n"
    "Question: {question}"
)
