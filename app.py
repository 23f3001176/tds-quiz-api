# app.py
import os
import asyncio
import re
from fastapi import FastAPI, Request, HTTPException
from playwright.sync_api import sync_playwright, Error as PWError
import requests

app = FastAPI()
# Change the default secret by setting the QUIZ_SECRET environment variable
SECRET = os.environ.get("QUIZ_SECRET", "change-me")

def fetch_page_snippet_sync(url: str, wait_ms: int = 1000) -> str:
    """Run Playwright (synchronous) and return a short text snippet from the page."""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            # navigate and wait for network idle (adjust timeout if needed)
            page.goto(url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(wait_ms)
            content = page.content()
            # strip scripts/styles and tags, collapse whitespace
            text = re.sub(r"<script.*?>.*?</script>", "", content, flags=re.S|re.I)
            text = re.sub(r"<style.*?>.*?</style>", "", text, flags=re.S|re.I)
            text_only = re.sub(r"<[^>]+>", " ", text)
            text_only = re.sub(r"\s+", " ", text_only).strip()
            snippet = text_only[:2000]
            context.close()
            browser.close()
            return snippet
    except PWError as e:
        raise RuntimeError(f"Playwright error: {e}")

def post_answer_to_submit(email: str, secret: str, url: str, answer: str) -> dict:
    """Post the answer JSON to the demo submit endpoint and return JSON response."""
    submit_url = "https://tds-llm-analysis.s-anand.net/submit"
    payload = {"email": email, "secret": secret, "url": url, "answer": answer}
    resp = requests.post(submit_url, json=payload, timeout=30)
    try:
        return resp.json()
    except Exception:
        return {"status_code": resp.status_code, "text": resp.text}

@app.post("/quiz")
async def receive_quiz(req: Request):
    # validate JSON body
    try:
        payload = await req.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # verify secret
    if payload.get("secret") != SECRET:
        raise HTTPException(status_code=403, detail="Invalid secret")

    url = payload.get("url")
    email = payload.get("email", "unknown@example.com")
    if not url:
        raise HTTPException(status_code=400, detail="No url provided")

    # run blocking Playwright code in a thread to avoid event-loop issues on Windows
    try:
        snippet = await asyncio.to_thread(fetch_page_snippet_sync, url, 1000)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch page: {e}")

    # prepare answer (for demo we send the snippet)
    answer = snippet or "no-text-found"

    # post to the submit endpoint (in a thread to keep endpoint responsive)
    try:
        submit_result = await asyncio.to_thread(post_answer_to_submit, email, SECRET, url, answer)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to POST answer: {e}")

    # return a compact response to the caller
    return {"status": "submitted", "submit_result": submit_result, "snippet_preview": snippet[:300]}
