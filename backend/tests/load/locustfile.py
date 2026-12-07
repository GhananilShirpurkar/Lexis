"""
Locust load test for Lexis RAG API.

Simulates 50 concurrent users, each registering, uploading a minimal 1-page PDF,
and executing vector-search RAG queries, while tracking p50/p99 query latency
and circuit breaker trips via /health.

Usage:
    FORCE_MOCK_LLM=1 FORCE_MOCK_S3=1 uvicorn app.main:app --host 127.0.0.1 --port 8000
    locust -f backend/tests/load/locustfile.py --headless -u 50 -r 10 -t 30s --host http://127.0.0.1:8000
"""

import json
import uuid

from locust import HttpUser, between, events, task

# Minimal valid 1-page PDF containing searchable text for pypdf/LlamaIndex extraction
MINIMAL_1_PAGE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
    b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
    b"4 0 obj << /Length 97 >> stream\n"
    b"BT /F1 12 Tf 72 720 Td "
    b"(Lexis distributed consensus failover completes in under 450ms with zero data loss.) Tj ET\n"
    b"endstream endobj\n"
    b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
    b"xref\n0 6\n"
    b"0000000000 65535 f \n"
    b"0000000009 00000 n \n"
    b"0000000058 00000 n \n"
    b"0000000115 00000 n \n"
    b"0000000241 00000 n \n"
    b"0000000388 00000 n \n"
    b"trailer << /Size 6 /Root 1 0 R >>\n"
    b"startxref\n456\n%%EOF\n"
)


class LexisRagUser(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self):
        self.token = None
        self.chat_id = None
        self.headers = {}

        email = f"loadtest_{uuid.uuid4().hex[:12]}@example.com"
        password = "LoadTestPassword123!"

        with self.client.post(
            "/auth/register",
            json={"email": email, "password": password},
            name="POST /auth/register",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 201):
                self.token = resp.json().get("access_token")
                self.headers = {"Authorization": f"Bearer {self.token}"}
                resp.success()
            else:
                resp.failure(f"Register failed: {resp.status_code} {resp.text}")
                return

        # Create a chat session and upload a 1-page PDF once per virtual user
        with self.client.post(
            "/chats",
            json={"title": "Load Test Session"},
            headers=self.headers,
            name="POST /chats",
            catch_response=True,
        ) as resp:
            if resp.status_code == 201:
                self.chat_id = resp.json()["id"]
                resp.success()
            else:
                resp.failure(f"Create chat failed: {resp.status_code}")
                return

        with self.client.post(
            "/documents/upload",
            files={"file": ("load_test_1page.pdf", MINIMAL_1_PAGE_PDF, "application/pdf")},
            data={"chat_id": self.chat_id},
            headers=self.headers,
            name="POST /documents/upload",
            catch_response=True,
        ) as resp:
            if resp.status_code == 201:
                resp.success()
            else:
                resp.failure(f"Upload failed: {resp.status_code} {resp.text}")
                self.chat_id = None

    @task
    def query_document(self):
        if not self.chat_id or not self.token:
            return

        with self.client.post(
            f"/chats/{self.chat_id}/messages",
            json={
                "content": "What is the failover latency target?",
                "provider": "gemini",
                "web_search": False,
            },
            headers=self.headers,
            name="POST /chats/{id}/messages (RAG)",
            stream=True,
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"Query failed: {resp.status_code}")
                return

            saw_done = False
            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="ignore")
                if line.startswith("data: "):
                    try:
                        payload = json.loads(line[6:])
                        if payload.get("type") == "done":
                            saw_done = True
                        elif payload.get("type") == "error":
                            resp.failure(f"SSE error: {payload.get('code')}")
                            return
                    except json.JSONDecodeError:
                        pass

            if saw_done:
                resp.success()
            else:
                resp.failure("SSE stream ended without done event")


@events.quitting.add_listener
def report_circuit_breakers(environment, **_kwargs):
    """Print p50/p99 query latency and circuit breaker trip counts on exit."""
    stats = environment.stats.get("POST /chats/{id}/messages (RAG)", "POST")
    p50 = int(stats.get_response_time_percentile(0.50) or 0) if stats else 0
    p99 = int(stats.get_response_time_percentile(0.99) or 0) if stats else 0

    cb_trips = 0
    try:
        import urllib.request

        host = environment.host or "http://127.0.0.1:8000"
        with urllib.request.urlopen(f"{host}/health", timeout=5) as r:
            health = json.loads(r.read().decode("utf-8"))
            breakers = health.get("circuit_breakers", {})
            cb_trips = sum(b.get("trips_total", 0) for b in breakers.values())
    except Exception as exc:
        print(f"[LoadTest] Could not fetch /health circuit breaker status: {exc}")

    print(
        f"\n[LoadTest Summary] p50={p50}ms, p99={p99}ms at 50 concurrent users. "
        f"CB opened {cb_trips} times.\n"
    )
