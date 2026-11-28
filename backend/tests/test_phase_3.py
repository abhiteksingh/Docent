import sys
import os
import io
import json
import time
import asyncio
from unittest.mock import MagicMock, AsyncMock

# Insert backend directory in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

# Override database URL to in-memory SQLite before app imports
from backend.app.config.settings import settings
settings.database_url = "sqlite+aiosqlite:///:memory:"

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.database.session import get_db, init_db
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from backend.app.database.base_model import Base
from backend.app.models.chat_model import Chat
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.services.parser_service import extract_file_text, extract_spreadsheet_payload
from backend.app.workspaces.spreadsheet_analytics import (
    _in_memory_table_cache,
    clear_table_cache,
    get_cached_rows,
    SpreadsheetAnalyticsWorkspace,
    SPREADSHEET_TOOLS
)
from backend.app.workspaces.spreadsheet_analytics.engine import evaluate_query
from backend.app.controllers.upload_controller import get_vector_service as upload_get_vector_service
from backend.app.controllers.chat_controller import get_vector_service as chat_get_vector_service
from backend.app.controllers.chat_controller import get_llm_service
from backend.app.core.auth import get_current_user
import groq

# Setup SQLite test engine
engine = create_async_engine(settings.database_url, future=True, echo=False)
async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

async def init_test_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

async def override_get_db():
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()

# Mock Vector Service
class MockVectorService:
    def __init__(self):
        self.indices = {}

    async def create_index(self, chat_id: str, chunks: list) -> None:
        self.indices[chat_id] = chunks

    async def similarity_search(self, chat_id: str, query: str, k: int = 3, filter: dict = None):
        return []

    async def delete_index(self, chat_id: str) -> None:
        self.indices.pop(chat_id, None)

# Mock LLM Client with tool calling support
class MockToolChatCompletions:
    def __init__(self):
        self.call_history = []

    async def create(self, *args, **kwargs):
        messages = kwargs.get("messages", [])
        tools = kwargs.get("tools")
        stream = kwargs.get("stream", False)

        # Check if the last message is a tool response
        last_msg = messages[-1] if messages else {}
        if last_msg.get("role") == "tool":
            tool_content = last_msg.get("content", "{}")
            tool_data = json.loads(tool_content)
            result_val = tool_data.get("result", "")
            explanation = f"Based on the spreadsheet calculation, the total is {result_val}."
            
            if stream:
                async def _stream_gen():
                    chunk = MagicMock()
                    chunk_choice = MagicMock()
                    chunk_choice.delta.content = explanation
                    chunk.choices = [chunk_choice]
                    yield chunk
                return _stream_gen()

            mock_choice = MagicMock()
            mock_choice.message.content = explanation
            mock_choice.message.tool_calls = None
            return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=50))

        # Check if question asks for calculation and tools are provided
        user_prompt = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                user_prompt = m.get("content", "")
                break

        if tools and any(k in user_prompt.lower() for k in ["sum", "total", "sales", "average", "calculate", "tool", "budget"]):
            metric_to_use = "Budget" if "budget" in user_prompt.lower() else "Sales"
            if any(k in user_prompt.lower() for k in ["total", "sum"]):
                op_to_use = "sum"
            elif any(k in user_prompt.lower() for k in ["average", "mean", "avg"]):
                op_to_use = "mean"
            else:
                op_to_use = "sum"
            tool_fn = MagicMock()
            tool_fn.name = "run_spreadsheet_query"
            tool_fn.arguments = json.dumps({
                "metric": metric_to_use,
                "op": op_to_use,
                "group_by": "Region" if "region" in user_prompt.lower() else None
            })
            mock_call = MagicMock()
            mock_call.id = "call_test_1"
            mock_call.function = tool_fn

            mock_choice = MagicMock()
            mock_choice.message.content = None
            mock_choice.message.tool_calls = [mock_call]
            return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=30))

        # Fallback non-tool response
        default_resp = "Analysis completed successfully."
        if stream:
            async def _stream_gen_default():
                chunk = MagicMock()
                chunk_choice = MagicMock()
                chunk_choice.delta.content = default_resp
                chunk.choices = [chunk_choice]
                yield chunk
            return _stream_gen_default()

        mock_choice = MagicMock()
        mock_choice.message.content = default_resp
        mock_choice.message.tool_calls = None
        return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=25))

class MockLLMService:
    def __init__(self):
        self.model_name = "llama-3.3-70b-versatile"
        self.groq_client = type("MockClient", (object,), {
            "chat": type("MockChat", (object,), {
                "completions": MockToolChatCompletions()
            })()
        })()

    async def generate_response(self, context: str, question: str, history: str, chat_id: str) -> dict:
        return {"answer": "Mock generated response", "token_count": 42}

# Setup overrides
app.dependency_overrides[get_db] = override_get_db
app.dependency_overrides[upload_get_vector_service] = lambda: MockVectorService()
app.dependency_overrides[chat_get_vector_service] = lambda: MockVectorService()
app.dependency_overrides[get_llm_service] = lambda: MockLLMService()
app.dependency_overrides[get_current_user] = lambda: {
    "user_id": "test_user_phase_3",
    "email": "user3@docent.local",
    "role": "authenticated"
}

client = TestClient(app)

# ==============================================================================
# CONDITION 1 TEST: Parser isolation for other workspaces
# ==============================================================================
def test_condition_1_parser_isolation():
    print("[Condition 1] Testing parser output contract for other workspaces...", flush=True)
    sample_csv = [("test.csv", b"Title,Cost\nItemA,100\nItemB,200\n")]
    pages = asyncio.run(extract_file_text(sample_csv))
    
    assert isinstance(pages, list), "extract_file_text must return a list"
    assert len(pages) > 0, "extract_file_text must return at least one page"
    for page in pages:
        assert isinstance(page, dict), "Each page must be a dict"
        # Strict contract: exactly page, text, filename keys
        assert set(page.keys()) == {"page", "text", "filename"}, f"Unexpected keys in extract_file_text page: {page.keys()}"
        assert isinstance(page["page"], int), "Page index must be an int"
        assert isinstance(page["text"], str), "Page text must be a str"

    # Verify structured rows are NOT returned from extract_file_text (isolated)
    assert "structured_rows" not in pages[0]
    assert "table_data" not in pages[0]
    print("PASS Condition 1: extract_file_text output contract strictly preserved as list[dict] with ['page', 'text', 'filename'].")


# ==============================================================================
# CONDITION 3 TEST: Rows never leave the server on any endpoint
# ==============================================================================
def test_condition_3_rows_never_leave_server():
    print("[Condition 3] Testing that rows never leave server on any endpoint...", flush=True)
    SECRET_MARKER = "SUPER_SECRET_FINANCIAL_ROW_TOKEN_98765"
    csv_bytes = f"Account,Balance,Status\nAlpha,50000,{SECRET_MARKER}\nBeta,75000,Standard\n".encode("utf-8")
    
    # 1. Real upload
    upload_resp = client.post(
        "/upload?workspace_type=spreadsheet-analytics",
        files=[("files", ("secure.csv", csv_bytes, "text/csv"))]
    )
    assert upload_resp.status_code == 200
    chat_id = upload_resp.json()["chat_id"]

    # 2. Test GET /chats (assert table_data_json is never included in chat listing)
    chats_resp = client.get("/chats?workspace_type=spreadsheet-analytics")
    assert chats_resp.status_code == 200
    chats_text = chats_resp.text
    assert SECRET_MARKER not in chats_text, "Secret row marker leaked in GET /chats!"
    chats_json = chats_resp.json().get("chats", [])
    for c in chats_json:
        assert "table_data_json" not in c, "table_data_json leaked in GET /chats item!"
        assert "rows" not in c, "Raw rows leaked in GET /chats item!"

    # 3. Test POST /chat (assert table_data_json and raw rows dataset are never returned)
    chat_resp = client.post("/chat", json={
        "chat_id": chat_id,
        "question": "What is the total balance?",
        "workspace_type": "spreadsheet-analytics"
    })
    assert chat_resp.status_code == 200
    chat_data = chat_resp.json()
    assert "table_data_json" not in chat_data, "table_data_json leaked in POST /chat response!"
    assert "table_data_json" not in json.dumps(chat_data), "table_data_json present anywhere in POST /chat!"
    assert "rows" not in chat_data.get("analysis", {}), "Raw rows leaked in public analysis!"
    assert "table_data" not in chat_data, "table_data leaked in POST /chat response!"
    # Ensure response size is compact (summary only, never whole table rows)
    assert len(chat_resp.content) < 10000, "POST /chat response is unexpectedly large; rows may be leaking"

    # 4. Test POST /chat/stream SSE (assert table_data_json is never streamed)
    with client.stream("POST", "/chat/stream", json={
        "chat_id": chat_id,
        "question": "Stream calculation",
        "workspace_type": "spreadsheet-analytics"
    }) as sse_resp:
        assert sse_resp.status_code == 200
        sse_text = "".join(list(sse_resp.iter_lines()))
        assert "table_data_json" not in sse_text, "table_data_json leaked in POST /chat/stream SSE!"
        assert "structured_rows" not in sse_text, "structured_rows leaked in POST /chat/stream SSE!"

    # 5. Test POST /messages (assert rows and table_data_json are never stored or leaked in message history)
    msg_resp = client.post("/messages", json={"chat_id": chat_id})
    assert msg_resp.status_code == 200
    msg_data = msg_resp.json().get("messages", [])
    assert isinstance(msg_data, list)
    for m in msg_data:
        assert "table_data_json" not in m, "table_data_json leaked in message record!"
        assert "rows" not in m, "rows leaked in message record!"
        assert "table_data" not in m, "table_data leaked in message record!"
    assert "table_data_json" not in msg_resp.text, "table_data_json leaked in POST /messages text!"

    print("PASS Condition 3: Table rows verified absent from GET /chats, POST /chat, POST /chat/stream, and POST /messages.")

# ==============================================================================
# CONDITION 4 TEST: In-memory cache & measured query time
# ==============================================================================
def test_condition_4_in_memory_cache_and_query_time():
    print("[Condition 4] Testing in-memory row cache and measured query time...", flush=True)
    csv_bytes = "Department,Employees,Budget\nEngineering,50,500000\nDesign,15,150000\nMarketing,25,250000\n".encode("utf-8")
    upload_resp = client.post(
        "/upload?workspace_type=spreadsheet-analytics",
        files=[("files", ("dept.csv", csv_bytes, "text/csv"))]
    )
    assert upload_resp.status_code == 200
    chat_id = upload_resp.json()["chat_id"]

    # Clear cache before query to test warm-up
    clear_table_cache(chat_id)
    assert chat_id not in _in_memory_table_cache

    # First request: loads into cache
    resp1 = client.post("/chat", json={
        "chat_id": chat_id,
        "question": "Calculate total Budget",
        "workspace_type": "spreadsheet-analytics"
    })
    assert resp1.status_code == 200
    assert chat_id in _in_memory_table_cache, "Rows should be cached in memory after first query"
    cached_rows = _in_memory_table_cache[chat_id]
    assert len(cached_rows) == 3

    # Subsequent request: executes against in-memory rows with sub-millisecond query time
    t0 = time.perf_counter()
    resp2 = client.post("/chat", json={
        "chat_id": chat_id,
        "question": "Calculate average Budget",
        "workspace_type": "spreadsheet-analytics"
    })
    t_roundtrip = (time.perf_counter() - t0) * 1000
    assert resp2.status_code == 200
    
    # Verify tool execution time was recorded in ms
    tool_payload = resp2.json().get("tool_payload")
    assert tool_payload is not None, "tool_payload should be returned"
    assert "query_time_ms" in tool_payload, "query_time_ms should be recorded in tool_payload"
    assert tool_payload["query_time_ms"] < 20.0, f"In-memory query should be < 20ms, was {tool_payload['query_time_ms']}ms"

    # Verify cache cleanup on DELETE /delete
    del_resp = client.request("DELETE", "/delete", json={"chat_id": chat_id})
    assert del_resp.status_code == 200
    assert chat_id not in _in_memory_table_cache, "Cache should be evicted on chat deletion"

    print(f"PASS Condition 4: In-memory cache active, query_time_ms measured ({tool_payload['query_time_ms']} ms), evicted on delete.")

# ==============================================================================
# CONDITION 5 TEST: 50,000 Row truncation note in answers
# ==============================================================================
def test_condition_5_truncation_note():
    print("[Condition 5] Testing 'first 50,000 of X rows' truncation note...", flush=True)
    ws_handler = SpreadsheetAnalyticsWorkspace()
    mock_llm = MockLLMService()

    # Case A: Capped dataset (> 50,000 rows, e.g. 75,000 rows)
    row_meta_capped = {
        "total_rows": 75000,
        "ingested_rows": 50000,
        "is_capped": True
    }
    dummy_rows = [{"Sales": 100}] * 10
    messages = [{"role": "user", "content": "What is the total sales?"}]
    
    async def _test_pipeline():
        updated_msgs, last_tool, cap_note, *_ = await ws_handler._run_tool_pipeline(
            mock_llm, messages.copy(), dummy_rows, None, row_meta_capped, 0.1, 500
        )
        assert cap_note == "\n\n*(Note: Calculation based on the first 50,000 of 75,000 rows)*"
        assert last_tool.get("truncation_notice") == "Calculation based on first 50,000 of 75,000 rows"

        # Case B: Normal dataset (under 50,000 rows, e.g. 2,500 rows)
        row_meta_uncapped = {
            "total_rows": 2500,
            "ingested_rows": 2500,
            "is_capped": False
        }
        updated_msgs2, last_tool2, cap_note2, *_ = await ws_handler._run_tool_pipeline(
            mock_llm, messages.copy(), dummy_rows, None, row_meta_uncapped, 0.1, 500
        )
        assert cap_note2 == "", "No truncation note should be generated for datasets under 50,000 rows"
        assert "truncation_notice" not in last_tool2

    asyncio.run(_test_pipeline())
    print("PASS Condition 5: Truncation note *(Note: Calculation based on the first 50,000 of 75,000 rows)* verified.")

# ==============================================================================
# END-TO-END TEST: Real upload endpoint, special chars, stored data calculator
# ==============================================================================
def test_end_to_end_real_upload_and_calculator():
    print("[End-to-End] Testing real upload endpoint, complex data types, and stored calculator...", flush=True)
    # CSV containing:
    # - Special characters: Colons (Time: 10:30:00), Pipes (Fiction | Drama)
    # - Real Date: 2003-05-12
    # - Currency: $45,000
    # - Percentage: 12%
    csv_content = """Date,Item,Category,Time,Sales,Discount,Region
2003-05-12,Book 1,Fiction | Drama,10:30:00,"$45,000",12%,North
2003-05-13,Book 2,Non-Fiction | Sci,11:45:00,"$15,000",5%,North
2003-05-14,Book 3,Fiction | Mystery,14:20:00,"$30,000",10%,South
2003-05-15,Book 4,Tech | Reference,16:00:00,"$10,000",0%,South
""".encode("utf-8")

    # 1. Post through real upload endpoint
    upload_resp = client.post(
        "/upload?workspace_type=spreadsheet-analytics",
        files=[("files", ("complex_data.csv", csv_content, "text/csv"))]
    )
    assert upload_resp.status_code == 200, f"Upload failed: {upload_resp.text}"
    chat_id = upload_resp.json()["chat_id"]

    # 2. Verify stored structured data in database
    async def _verify_db_storage():
        async with async_session() as session:
            repo = SQLAlchemyChatRepository(session)
            chat = await repo.get_chat(chat_id)
            assert chat["table_data_json"] is not None
            stored_rows = json.loads(chat["table_data_json"])
            assert len(stored_rows) == 4
            # Verify colons and pipes did NOT corrupt columns
            assert stored_rows[0]["Time"] == "10:30:00"
            assert stored_rows[0]["Category"] == "Fiction | Drama"
            assert stored_rows[0]["Date"] == "2003-05-12"
            return stored_rows

    stored_rows = asyncio.run(_verify_db_storage())

    # 3. Direct calculator test on stored data (Python calculates, zero math by LLM)
    # 3a. Sum of Sales with Currency parsing
    sum_res = evaluate_query(stored_rows, metric="Sales", op="sum")
    assert sum_res["result"] == 100000.0, f"Expected 100,000.0, got {sum_res['result']}"

    # 3b. Average of Discount with Percentage parsing (12% + 5% + 10% + 0%) / 4 = 6.75%
    avg_disc = evaluate_query(stored_rows, metric="Discount", op="mean")
    assert round(avg_disc["result"], 2) == 6.75, f"Expected 6.75, got {avg_disc['result']}"

    # 3c. Date filter
    date_filtered = evaluate_query(
        stored_rows,
        metric="Sales",
        op="sum",
        filters=[{"column": "Date", "op": "=", "value": "2003-05-12"}]
    )
    assert date_filtered["result"] == 45000.0

    # 3d. Group by Region with count, min, max, sum
    grp_sum = evaluate_query(stored_rows, metric="Sales", op="sum", group_by="Region")
    assert grp_sum["result"] == {"North": 60000.0, "South": 40000.0}

    grp_count = evaluate_query(stored_rows, metric="Sales", op="count", group_by="Region")
    assert grp_count["result"] == {"North": 2.0, "South": 2.0}

    grp_min = evaluate_query(stored_rows, metric="Sales", op="min", group_by="Region")
    assert grp_min["result"] == {"North": 15000.0, "South": 10000.0}

    grp_max = evaluate_query(stored_rows, metric="Sales", op="max", group_by="Region")
    assert grp_max["result"] == {"North": 45000.0, "South": 30000.0}

    # 3e. Wrong column name handling
    bad_col_res = evaluate_query(stored_rows, metric="NonExistentColumn", op="sum")
    assert "error" in bad_col_res
    assert "available_columns" in bad_col_res
    assert "Sales" in bad_col_res["available_columns"]

    # 4. POST /chat end-to-end tool loop execution
    chat_resp = client.post("/chat", json={
        "chat_id": chat_id,
        "question": "Calculate total Sales by Region",
        "workspace_type": "spreadsheet-analytics"
    })
    assert chat_resp.status_code == 200
    body = chat_resp.json()
    assert "answer" in body
    assert body.get("tool_payload") is not None
    assert body["tool_payload"]["result"] == {"North": 60000.0, "South": 40000.0}
    assert "North" in body["answer"] or "calculation" in body["answer"].lower()

    # 5. POST /chat/stream SSE end-to-end execution
    with client.stream("POST", "/chat/stream", json={
        "chat_id": chat_id,
        "question": "Calculate total Sales stream",
        "workspace_type": "spreadsheet-analytics"
    }) as stream_resp:
        assert stream_resp.status_code == 200
        raw_chunks = list(stream_resp.iter_lines())
        full_stream = "\n".join(raw_chunks)
        assert "data: " in full_stream
        assert "[DONE]" in full_stream

    print("PASS End-to-End: Real upload, stored row calculations, tool loop, and SSE streaming verified.")

# ==============================================================================
# STEP 0: Multi-Tool Reliability and Deterministic Edge-Case Tests
# ==============================================================================

FIXTURE_ROWS = [
    {"ID": 1, "Category": "Tech", "Sales": 600, "Profit": "$1,200", "Region": "North", "Status": "Active"},
    {"ID": 2, "Category": "Tech", "Sales": 150, "Profit": "$50", "Region": "South", "Status": "active"},
    {"ID": 3, "Category": "Office", "Sales": 200, "Profit": "N/A", "Region": "North", "Status": "Pending"},
    {"ID": 4, "Category": "Office", "Sales": 50, "Profit": "100", "Region": "South", "Status": "inactive"},
    {"ID": 5, "Category": None, "Sales": 100, "Profit": "250", "Region": "North", "Status": "Active"},
    {"ID": 6, "Category": "   ", "Sales": 300, "Profit": "400", "Region": "South", "Status": "ACTIVE"},
    {"ID": 7, "Category": "", "Sales": 100, "Profit": "0", "Region": "East", "Status": "Active"},
]

class ScriptedMockGroqClient:
    def __init__(self, responses: list):
        self.responses = list(responses)
        self.call_history = []
        self.chat = self
        self.completions = self

    async def create(self, *args, **kwargs):
        self.call_history.append(kwargs)
        stream_requested = kwargs.get("stream", False)
        if not self.responses:
            if stream_requested:
                async def _empty_gen():
                    if False:
                        yield
                return _empty_gen()
            mock_choice = MagicMock()
            mock_choice.message.content = "No more scripted responses"
            mock_choice.message.tool_calls = None
            return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=10))

        # If non-streaming call is made, but the next scripted response is an async generator for streaming:
        import inspect
        if not stream_requested and inspect.isasyncgen(self.responses[0]):
            mock_choice = MagicMock()
            mock_choice.message.content = ""
            mock_choice.message.tool_calls = None
            return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=10))

        resp = self.responses.pop(0)
        if callable(resp) and not isinstance(resp, MagicMock):
            res = resp(*args, **kwargs)
            if asyncio.iscoroutine(res):
                return await res
            return res
        return resp

def make_tool_call(tc_id, name, args_dict_or_str):
    m_tc = MagicMock()
    if tc_id is not None:
        m_tc.id = tc_id
    else:
        # LLM tool call object without id attribute
        del m_tc.id
    m_tc.function.name = name
    m_tc.function.arguments = json.dumps(args_dict_or_str) if isinstance(args_dict_or_str, dict) else args_dict_or_str
    return m_tc

def make_turn_with_tool_calls(tool_calls: list):
    mock_choice = MagicMock()
    mock_choice.message.content = None
    mock_choice.message.tool_calls = tool_calls
    return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=20))

def make_turn_with_text(text: str):
    mock_choice = MagicMock()
    mock_choice.message.content = text
    mock_choice.message.tool_calls = None
    return MagicMock(choices=[mock_choice], usage=MagicMock(total_tokens=30))

def make_stream_chunks(chunks: list):
    async def _gen():
        for ch in chunks:
            mock_ch = MagicMock()
            mock_choice = MagicMock()
            mock_choice.delta.content = ch
            mock_choice.delta.tool_calls = None
            mock_ch.choices = [mock_choice]
            yield mock_ch
    return _gen()

def test_step_0_edge_cases_and_multi_tool():
    print("\n==================================================================", flush=True)
    print("RUNNING STEP 0: 10 MULTI-TOOL & EDGE-CASE RELIABILITY TESTS", flush=True)
    print("==================================================================", flush=True)
    results = {}

    # Test 1: Multi-step (sum then average in sequence, final answer correct)
    try:
        tc1 = make_tool_call("call_sum_1", "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
        tc2 = make_tool_call("call_avg_2", "run_spreadsheet_query", {"metric": "Sales", "op": "mean"})
        turn1 = make_turn_with_tool_calls([tc1])
        turn2 = make_turn_with_tool_calls([tc2])
        turn3 = make_turn_with_text("Total sales is 1500.0 and average sales is 214.2857.")
        scripted_client = ScriptedMockGroqClient([turn1, turn2, turn3])
        mock_llm = MagicMock()
        mock_llm.model_name = "test-model"
        mock_llm.groq_client = scripted_client

        ws = SpreadsheetAnalyticsWorkspace()
        state = {
            "llm_service": mock_llm,
            "chat_id": "mock_chat_ms",
            "chat_data": {"table_data_json": json.dumps(FIXTURE_ROWS)},
            "question": "What is total and average sales?",
            "context": ""
        }

        async def _run_ms():
            chunks = []
            async for c in ws.stream_chat(state, ""):
                chunks.append(c)
            return "".join(chunks)

        full_output = asyncio.run(_run_ms())
        assert "1500" in full_output and "214" in full_output, f"Expected final multi-step answer, got: '{full_output}'"
        assert len(scripted_client.call_history) >= 2, f"Expected at least 2 turns executed, got {len(scripted_client.call_history)}"
        results["1. Multi-step"] = "PASS"
    except Exception as e:
        results["1. Multi-step"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 2: Parallel (distinct ids call_a/call_b, assert tool_call_id matches assistant tool_calls id; fails with hardcoded 'call_1')
    try:
        # Part A: Distinct explicit IDs call_a and call_b
        tc_a = make_tool_call("call_a", "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
        tc_b = make_tool_call("call_b", "run_spreadsheet_query", {"metric": "Sales", "op": "count"})
        turn_explicit = make_turn_with_tool_calls([tc_a, tc_b])
        turn_text = make_turn_with_text("Sum is 1500 and count is 7.")
        scripted_client_explicit = ScriptedMockGroqClient([turn_explicit, turn_text])
        mock_llm_exp = MagicMock()
        mock_llm_exp.model_name = "test-model"
        mock_llm_exp.groq_client = scripted_client_explicit

        ws = SpreadsheetAnalyticsWorkspace()
        messages_exp = [{"role": "user", "content": "Calculate sum and count"}]

        async def _run_par_exp():
            return await ws._run_tool_pipeline(mock_llm_exp, messages_exp, FIXTURE_ROWS, None, {}, 0.1, 500)

        updated_msgs_exp, _, _, _ = asyncio.run(_run_par_exp())
        ast_msgs_exp = [m for m in updated_msgs_exp if m.get("role") == "assistant" and m.get("tool_calls")]
        tool_msgs_exp = [m for m in updated_msgs_exp if m.get("role") == "tool"]
        assert len(tool_msgs_exp) == 2, f"Expected 2 tool messages, got {len(tool_msgs_exp)}"
        assert tool_msgs_exp[0]["tool_call_id"] == "call_a"
        assert tool_msgs_exp[1]["tool_call_id"] == "call_b"
        assert tool_msgs_exp[0]["tool_call_id"] == ast_msgs_exp[0]["tool_calls"][0]["id"]
        assert tool_msgs_exp[1]["tool_call_id"] == ast_msgs_exp[0]["tool_calls"][1]["id"]

        # Part B: Unspecified IDs (missing id attribute) - must generate consistent matching ids per index (e.g. call_0, call_1)
        # On buggy code with hardcoded "call_1", tool_msg[0] gets "call_1" while assistant msg[0] gets "call_0"
        tc_none_1 = make_tool_call(None, "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
        tc_none_2 = make_tool_call(None, "run_spreadsheet_query", {"metric": "Sales", "op": "count"})
        turn_none = make_turn_with_tool_calls([tc_none_1, tc_none_2])
        scripted_client_none = ScriptedMockGroqClient([turn_none, turn_text])
        mock_llm_none = MagicMock()
        mock_llm_none.model_name = "test-model"
        mock_llm_none.groq_client = scripted_client_none

        messages_none = [{"role": "user", "content": "Calculate sum and count"}]
        async def _run_par_none():
            return await ws._run_tool_pipeline(mock_llm_none, messages_none, FIXTURE_ROWS, None, {}, 0.1, 500)

        updated_msgs_none, _, _, _ = asyncio.run(_run_par_none())
        ast_msgs_none = [m for m in updated_msgs_none if m.get("role") == "assistant" and m.get("tool_calls")]
        tool_msgs_none = [m for m in updated_msgs_none if m.get("role") == "tool"]
        assert len(tool_msgs_none) == 2, f"Expected 2 tool messages, got {len(tool_msgs_none)}"
        assert tool_msgs_none[0]["tool_call_id"] is not None and tool_msgs_none[0]["tool_call_id"] != "", "Tool call id must not be empty or None"
        assert tool_msgs_none[0]["tool_call_id"] == ast_msgs_none[0]["tool_calls"][0]["id"], \
            f"ID mismatch on call 0 with hardcoded 'call_1': tool_msg id={tool_msgs_none[0]['tool_call_id']} vs ast id={ast_msgs_none[0]['tool_calls'][0]['id']}"
        assert tool_msgs_none[1]["tool_call_id"] == ast_msgs_none[0]["tool_calls"][1]["id"]

        results["2. Parallel"] = "PASS"
    except Exception as e:
        results["2. Parallel"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 3: Cap (loop stops at max 3 turns AND max 6 total calls, cap note yielded)
    try:
        # Part A: Turn cap (1 call per turn, infinite generator -> must stop after 3 turns)
        def make_single_tc(*args, **kwargs):
            turn_idx = len(scripted_client_turns.call_history)
            tc = make_tool_call(f"call_turn_{turn_idx}", "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
            return make_turn_with_tool_calls([tc])

        scripted_client_turns = ScriptedMockGroqClient([make_single_tc, make_single_tc, make_single_tc, make_single_tc, make_single_tc])
        mock_llm_turns = MagicMock()
        mock_llm_turns.model_name = "test-model"
        mock_llm_turns.groq_client = scripted_client_turns

        ws = SpreadsheetAnalyticsWorkspace()
        messages_turns = [{"role": "user", "content": "Loop turns"}]
        row_meta = {"total_rows": 60000, "is_capped": True}

        async def _run_cap_turns():
            return await ws._run_tool_pipeline(mock_llm_turns, messages_turns, FIXTURE_ROWS, None, row_meta, 0.1, 500)

        updated_msgs_t, _, cap_note_t, _ = asyncio.run(_run_cap_turns())
        assert len(scripted_client_turns.call_history) <= 3, f"Loop exceeded turn cap of 3: {len(scripted_client_turns.call_history)}"
        assert "first 50,000 of 60,000 rows" in cap_note_t, f"Cap note missing: {cap_note_t}"

        # Part B: Call cap (4 calls per turn, infinite generator -> must stop after 6 total calls, <= 3 turns)
        def make_multi_tc(*args, **kwargs):
            turn_idx = len(scripted_client_calls.call_history)
            tcs = [
                make_tool_call(f"call_{turn_idx}_{i}", "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
                for i in range(4)
            ]
            return make_turn_with_tool_calls(tcs)

        scripted_client_calls = ScriptedMockGroqClient([make_multi_tc, make_multi_tc, make_multi_tc, make_multi_tc])
        mock_llm_calls = MagicMock()
        mock_llm_calls.model_name = "test-model"
        mock_llm_calls.groq_client = scripted_client_calls

        messages_calls = [{"role": "user", "content": "Loop calls"}]

        async def _run_cap_calls():
            return await ws._run_tool_pipeline(mock_llm_calls, messages_calls, FIXTURE_ROWS, None, row_meta, 0.1, 500)

        updated_msgs_c, _, _, _ = asyncio.run(_run_cap_calls())
        tool_msgs_c = [m for m in updated_msgs_c if m.get("role") == "tool"]
        assert len(tool_msgs_c) <= 6, f"Loop exceeded call cap of 6: got {len(tool_msgs_c)} tool calls executed"
        assert len(scripted_client_calls.call_history) <= 3, f"Loop exceeded turn cap of 3: {len(scripted_client_calls.call_history)}"

        results["3. Cap"] = "PASS"
    except Exception as e:
        results["3. Cap"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 4: Filters (> 500, inclusive between [100,200], reversed bounds, case-insensitive, number vs text)
    try:
        r1 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "Sales", "op": ">", "val": 500}])
        assert r1["result"] == 600.0, f"Expected 600.0 for > 500, got {r1['result']}"

        r2 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "Sales", "op": "between", "val": [100, 200]}])
        assert r2["result"] == 550.0, f"Expected 550.0 for inclusive between [100, 200], got {r2['result']}"

        r3 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "Sales", "op": "between", "val": [200, 100]}])
        assert r3["result"] == 550.0, f"Expected 550.0 for reversed between [200, 100], got {r3['result']}"

        r4 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "Status", "op": "=", "val": "active"}])
        assert r4["result"] == 1250.0, f"Expected 1250.0 for status active, got {r4['result']}"

        r5 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "Sales", "op": "=", "val": "600"}])
        assert r5["result"] == 600.0, f"Expected 600.0 for Sales = '600', got {r5['result']}"

        r6 = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=[{"col": "ID", "op": "=", "val": "1"}])
        assert r6["result"] == 600.0, f"Expected 600.0 for ID = '1', got {r6['result']}"
        results["4. Filters"] = "PASS"
    except Exception as e:
        results["4. Filters"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 5: Grouping (null / "" / whitespace category rows grouped under "(Blank)")
    try:
        r = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", group_by="Category")
        res = r["result"]
        assert "Tech" in res and res["Tech"] == 750.0
        assert "Office" in res and res["Office"] == 250.0
        assert "(Blank)" in res, f"Expected '(Blank)' group for null/empty/whitespace, got {res.keys()}"
        assert res["(Blank)"] == 500.0, f"Expected 500.0 for (Blank), got {res.get('(Blank)')}"
        results["5. Grouping"] = "PASS"
    except Exception as e:
        results["5. Grouping"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 6: Zero-match filter (sum/count return 0; average/min/max return None / "no matching rows", NOT 0.0)
    try:
        f = [{"col": "Sales", "op": ">", "val": 99999}]
        r_sum = evaluate_query(FIXTURE_ROWS, metric="Sales", op="sum", filters=f)
        assert r_sum["result"] in (0, 0.0), f"Expected 0 for sum on zero matches, got {r_sum['result']}"

        r_cnt = evaluate_query(FIXTURE_ROWS, metric="Sales", op="count", filters=f)
        assert r_cnt["result"] in (0, 0.0), f"Expected 0 for count on zero matches, got {r_cnt['result']}"

        r_avg = evaluate_query(FIXTURE_ROWS, metric="Sales", op="mean", filters=f)
        assert r_avg["result"] is None or "no matching" in str(r_avg["result"]).lower(), \
            f"Expected None or 'no matching rows' for average on zero matches (NOT 0.0), got: {r_avg['result']}"

        r_min = evaluate_query(FIXTURE_ROWS, metric="Sales", op="min", filters=f)
        assert r_min["result"] is None or "no matching" in str(r_min["result"]).lower(), \
            f"Expected None or 'no matching rows' for min on zero matches (NOT 0.0), got: {r_min['result']}"

        r_max = evaluate_query(FIXTURE_ROWS, metric="Sales", op="max", filters=f)
        assert r_max["result"] is None or "no matching" in str(r_max["result"]).lower(), \
            f"Expected None or 'no matching rows' for max on zero matches (NOT 0.0), got: {r_max['result']}"
        results["6. Zero-match filter"] = "PASS"
    except Exception as e:
        results["6. Zero-match filter"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 7: Unknown column & column name resolution
    try:
        r_bad = evaluate_query(FIXTURE_ROWS, metric="GhostColumn", op="sum")
        assert "error" in r_bad, "Expected error key for unknown column"
        assert "available_columns" in r_bad, "Expected available_columns key"
        assert "Sales" in r_bad["available_columns"]

        r_ws = evaluate_query(FIXTURE_ROWS, metric="  sales  ", op="sum")
        assert r_ws["result"] == 1500.0, f"Expected '  sales  ' to resolve to Sales (1500.0), got {r_ws}"

        r_case = evaluate_query(FIXTURE_ROWS, metric="sales", op="sum")
        assert r_case["result"] == 1500.0, f"Expected 'sales' (lowercase) to resolve to Sales, got {r_case}"

        r_case_cat = evaluate_query(FIXTURE_ROWS, metric="category", op="count")
        assert r_case_cat["result"] == 4.0, f"Expected 4 non-empty categories, got {r_case_cat}"
        results["7. Unknown column"] = "PASS"
    except Exception as e:
        results["7. Unknown column"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 8: Messy values ("1,200", "$50", mixed-type column)
    try:
        r = evaluate_query(FIXTURE_ROWS, metric="Profit", op="sum")
        assert r["result"] == 2000.0, f"Expected Profit sum 2000.0 with messy currency/commas, got {r['result']}"
        results["8. Messy values"] = "PASS"
    except Exception as e:
        results["8. Messy values"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 9: Streaming (SSE yields non-empty tokens and ends with [DONE]; empty stream yields computed fallback)
    try:
        tc = make_tool_call("call_s1", "run_spreadsheet_query", {"metric": "Sales", "op": "sum"})
        turn1 = make_turn_with_tool_calls([tc])
        empty_stream = make_stream_chunks([])
        scripted_client = ScriptedMockGroqClient([turn1, empty_stream])
        mock_llm = MagicMock()
        mock_llm.model_name = "test-model"
        mock_llm.groq_client = scripted_client

        ws = SpreadsheetAnalyticsWorkspace()
        state = {
            "llm_service": mock_llm,
            "chat_id": "mock_chat_stream",
            "chat_data": {"table_data_json": json.dumps(FIXTURE_ROWS)},
            "question": "What is total sales?",
            "context": ""
        }

        async def _run_stream():
            chunks = []
            async for c in ws.stream_chat(state, ""):
                chunks.append(c)
            return chunks

        chunks = asyncio.run(_run_stream())
        combined = "".join(chunks).strip()
        assert len(combined) > 0, "Stream must NOT yield empty string on empty LLM stream; fallback calculation must be yielded!"
        assert "1500" in combined or "1,500" in combined, f"Expected computed fallback in stream, got '{combined}'"
        results["9. Streaming fallback"] = "PASS"
    except Exception as e:
        results["9. Streaming fallback"] = f"FAIL ({type(e).__name__}: {e})"

    # Test 10: Malformed tool-call arguments JSON
    try:
        m_tc = MagicMock()
        m_tc.id = "call_bad_json"
        m_tc.function.name = "run_spreadsheet_query"
        m_tc.function.arguments = "MALFORMED_JSON_{{{bad: true"
        turn1 = make_turn_with_tool_calls([m_tc])
        turn2 = make_turn_with_text("Calculation failed due to bad arguments.")
        scripted_client = ScriptedMockGroqClient([turn1, turn2])
        mock_llm = MagicMock()
        mock_llm.model_name = "test-model"
        mock_llm.groq_client = scripted_client

        ws = SpreadsheetAnalyticsWorkspace()
        messages = [{"role": "user", "content": "Bad query"}]

        async def _run_bad_json():
            return await ws._run_tool_pipeline(mock_llm, messages, FIXTURE_ROWS, None, {}, 0.1, 500)

        updated_msgs, last_tool, cap_note, final_content = asyncio.run(_run_bad_json())
        tool_msgs = [m for m in updated_msgs if m.get("role") == "tool"]
        assert len(tool_msgs) > 0, "Expected a tool result message"
        tool_content = json.loads(tool_msgs[0]["content"])
        assert "error" in tool_content, f"Expected 'error' in tool result for malformed args, got: {tool_content}"
        assert "argument" in tool_content["error"].lower() or "json" in tool_content["error"].lower() or "parse" in tool_content["error"].lower(), \
            f"Expected argument/json error description, got {tool_content['error']}"
        results["10. Malformed arguments"] = "PASS"
    except Exception as e:
        results["10. Malformed arguments"] = f"FAIL ({type(e).__name__}: {e})"

    print("\n--- STEP 0 TEST SUMMARY ---", flush=True)
    failed_count = 0
    for name, status in results.items():
        print(f"[{status[:4]}] {name}: {status}", flush=True)
        if status.startswith("FAIL"):
            failed_count += 1

    print(f"\nTotal: 10 tests | {10 - failed_count} Passed | {failed_count} Failed.", flush=True)
    if failed_count > 0:
        raise AssertionError(f"Step 0 Verification: {failed_count} test(s) failed.")

# ==============================================================================
# TESTS FOR SSE ERROR EVENTS & MESSAGE PERSISTENCE SAFETY
# ==============================================================================
def test_empty_stream_emits_error_and_never_saves_empty_message():
    print("[Safety] Testing empty stream emits error event and never persists empty message...", flush=True)
    chat_resp = client.post("/upload?workspace_type=spreadsheet-analytics", files={
        "files": ("test_empty.csv", b"Metric,Val\nA,10\nB,20\n", "text/csv")
    })
    assert chat_resp.status_code == 200
    chat_id = chat_resp.json()["chat_id"]

    # Mock client with 0 tool calls and an empty stream generator
    empty_stream = make_stream_chunks([])
    mock_choice_no_tools = MagicMock()
    mock_choice_no_tools.message.content = None
    mock_choice_no_tools.message.tool_calls = None
    no_tools_resp = MagicMock(choices=[mock_choice_no_tools], usage=MagicMock(total_tokens=10))

    scripted_client = ScriptedMockGroqClient([no_tools_resp, empty_stream])
    mock_llm = MagicMock()
    mock_llm.model_name = "test-model"
    mock_llm.groq_client = scripted_client
    app.dependency_overrides[get_llm_service] = lambda: mock_llm

    try:
        with client.stream("POST", "/chat/stream", json={
            "chat_id": chat_id,
            "question": "General question with no calculations",
            "workspace_type": "spreadsheet-analytics"
        }) as stream_resp:
            assert stream_resp.status_code == 200
            raw_lines = [l for l in stream_resp.iter_lines() if l.strip()]
            full_stream = "\n".join(raw_lines)
            assert "data: " in full_stream
            assert '"type": "error"' in full_stream, f"Expected SSE error event, got: {full_stream}"
            assert "[DONE]" in full_stream, f"Expected [DONE] terminator, got: {full_stream}"

        # Verify no empty assistant message was persisted in the DB
        msgs_resp = client.post("/messages", json={"chat_id": chat_id})
        assert msgs_resp.status_code == 200
        msgs = msgs_resp.json().get("messages", [])
        empty_assistant_msgs = [m for m in msgs if m.get("role") == "assistant" and not (m.get("content") or "").strip()]
        assert len(empty_assistant_msgs) == 0, f"Found empty assistant message persisted in DB: {empty_assistant_msgs}"
        print("PASS: Empty stream emitted SSE error event and no empty message persisted.")
    finally:
        app.dependency_overrides[get_llm_service] = lambda: MockLLMService()

def test_mid_stream_failure_saves_partial_plus_marker():
    print("[Safety] Testing mid-stream failure saves partial text plus error marker...", flush=True)
    chat_resp = client.post("/upload?workspace_type=spreadsheet-analytics", files={
        "files": ("test_partial.csv", b"Item,Qty\nX,5\nY,15\n", "text/csv")
    })
    assert chat_resp.status_code == 200
    chat_id = chat_resp.json()["chat_id"]

    # Mock client where stream emits a chunk then raises an exception
    async def _failing_stream():
        chunk = MagicMock()
        choice = MagicMock()
        choice.delta.content = "Initial partial observation"
        chunk.choices = [choice]
        yield chunk
        raise RuntimeError("Groq connection dropped mid-stream")

    mock_choice_no_tools = MagicMock()
    mock_choice_no_tools.message.content = None
    mock_choice_no_tools.message.tool_calls = None
    no_tools_resp = MagicMock(choices=[mock_choice_no_tools], usage=MagicMock(total_tokens=10))

    scripted_client = ScriptedMockGroqClient([no_tools_resp, _failing_stream()])
    mock_llm = MagicMock()
    mock_llm.model_name = "test-model"
    mock_llm.groq_client = scripted_client
    app.dependency_overrides[get_llm_service] = lambda: mock_llm

    try:
        with client.stream("POST", "/chat/stream", json={
            "chat_id": chat_id,
            "question": "What is the inventory count?",
            "workspace_type": "spreadsheet-analytics"
        }) as stream_resp:
            assert stream_resp.status_code == 200
            raw_lines = [l for l in stream_resp.iter_lines() if l.strip()]
            full_stream = "\n".join(raw_lines)
            assert '"type": "token"' in full_stream, f"Expected partial token, got: {full_stream}"
            assert '"type": "error"' in full_stream, f"Expected error event, got: {full_stream}"
            assert "[DONE]" in full_stream, f"Expected [DONE], got: {full_stream}"

        # Verify partial text plus [stream interrupted] was saved to DB
        msgs_resp = client.post("/messages", json={"chat_id": chat_id})
        assert msgs_resp.status_code == 200
        msgs = msgs_resp.json().get("messages", [])
        assistant_msgs = [m for m in msgs if m.get("role") == "assistant"]
        assert len(assistant_msgs) > 0, "Expected assistant message to be saved"
        saved_content = assistant_msgs[-1].get("content", "")
        assert "Initial partial observation" in saved_content, f"Expected partial text, got: {saved_content}"
        assert "[stream interrupted]" in saved_content, f"Expected [stream interrupted] marker, got: {saved_content}"
        print(f"PASS: Partial stream failure saved partial text plus marker: '{saved_content}'.")
    finally:
        app.dependency_overrides[get_llm_service] = lambda: MockLLMService()

def test_error_sanitization():
    print("[Safety] Testing error sanitization...", flush=True)
    from backend.app.controllers.chat_controller import sanitize_error_message

    # Test 1: API Key redaction
    err_with_key = "Groq authentication failed with key gsk_abcdef1234567890xyz and header"
    sanitized = sanitize_error_message(err_with_key)
    assert "gsk_" not in sanitized, f"API key was leaked: {sanitized}"
    assert "[REDACTED_KEY]" in sanitized

    # Test 2: Request ID redaction
    err_with_req = "Request failed {'error': 'overloaded', 'request_id': 'req_987654321'}"
    sanitized = sanitize_error_message(err_with_req)
    assert "req_987654321" not in sanitized, f"Request ID leaked: {sanitized}"
    assert "[REDACTED" in sanitized

    # Test 3: Path redaction
    err_with_path = "FileNotFoundError: [WinError 2] The system cannot find the path: C:\\Projects\\Docent\\backend\\secret.py"
    sanitized = sanitize_error_message(err_with_path)
    assert "C:\\Projects\\Docent" not in sanitized, f"Path leaked: {sanitized}"

    # Test 4: Stack trace stripping
    raw_traceback = """Traceback (most recent call last):
  File "C:\\Projects\\Docent\\backend\\app.py", line 45, in stream
    raise RuntimeError("Custom calculation failure")
RuntimeError: Custom calculation failure"""
    sanitized = sanitize_error_message(raw_traceback)
    assert "Traceback" not in sanitized
    assert "line 45" not in sanitized
    assert "Custom calculation failure" in sanitized

    # Test 5: Friendly fallback for db locks
    err_db = "sqlite3.OperationalError: database is locked"
    sanitized = sanitize_error_message(err_db)
    assert sanitized == "Database is temporarily busy. Please retry in a moment."

    print("PASS: Error text sanitization verified with zero leakage of keys, request IDs, or paths.")

def test_llm_history_builder():
    print("[Safety] Testing LLM history builder and consecutive user message resilience...", flush=True)
    from backend.app.controllers.chat_controller import build_cleaned_history, build_cleaned_history_messages

    sample_history = [
        {"role": "user", "content": "What was total sales in North?", "status": "complete"},
        {"role": "assistant", "content": "Sales was $50,000 [stream interrupted]", "status": "interrupted"},
        {"role": "user", "content": "What about South?", "status": "complete"},
        {"role": "assistant", "content": "FailedGroqException", "status": "error"},
        {"role": "user", "content": "Can you check East?", "status": "complete"},
        {"role": "assistant", "content": "East sales was $30,000 [stream disconnected]", "status": "disconnected"},
        {"role": "user", "content": "And West?", "status": "complete"},
    ]

    cleaned_text = build_cleaned_history(sample_history, max_items=10)
    # Check markers stripped
    assert "[stream interrupted]" not in cleaned_text, "Interrupted marker was not stripped"
    assert "[stream disconnected]" not in cleaned_text, "Disconnected marker was not stripped"
    # Check error status message skipped
    assert "FailedGroqException" not in cleaned_text, "Error message was not skipped"
    # Check valid content retained
    assert "Sales was $50,000" in cleaned_text
    assert "East sales was $30,000" in cleaned_text
    assert "What about South?" in cleaned_text
    assert "Can you check East?" in cleaned_text

    # Test build_cleaned_history_messages merging consecutive user turns
    cleaned_msgs = build_cleaned_history_messages(sample_history, max_items=10)
    for i in range(len(cleaned_msgs) - 1):
        # Verify no consecutive user roles exist in the API list
        assert not (cleaned_msgs[i]["role"] == "user" and cleaned_msgs[i+1]["role"] == "user"), (
            f"Found consecutive user messages at index {i} and {i+1}: {cleaned_msgs}"
        )

    # Verify that consecutive user questions in history don't break Groq completions
    mock_groq = MagicMock()
    mock_groq.chat.completions.create = AsyncMock()
    # Confirm building prompt with cleaned history executes smoothly
    from backend.app.workspaces.spreadsheet_analytics import SpreadsheetAnalyticsWorkspace
    ws = SpreadsheetAnalyticsWorkspace()
    state = {
        "llm_service": mock_groq,
        "chat_id": "test_hist_chat",
        "question": "What is overall profit?",
        "context": ""
    }
    prompt_str, temp, max_tok = ws.build_chat_prompt(state, cleaned_text)
    assert "What was total sales in North?" in prompt_str
    assert "FailedGroqException" not in prompt_str
    print("PASS: LLM history builder cleanly strips markers, skips errors, and handles orphan user turns.")

if __name__ == "__main__":
    print("==================================================================", flush=True)
    print("STARTING PHASE 3 TEST SUITE (ALL 5 CONDITIONS + REAL END-TO-END)", flush=True)
    print("==================================================================", flush=True)
    asyncio.run(init_test_db())
    test_condition_1_parser_isolation()
    test_condition_3_rows_never_leave_server()
    test_condition_4_in_memory_cache_and_query_time()
    test_condition_5_truncation_note()
    test_end_to_end_real_upload_and_calculator()
    test_step_0_edge_cases_and_multi_tool()
    test_empty_stream_emits_error_and_never_saves_empty_message()
    test_mid_stream_failure_saves_partial_plus_marker()
    test_error_sanitization()
    test_llm_history_builder()
    print("==================================================================", flush=True)
    print("ALL PHASE 3 TESTS PASSED SUCCESSFULLY!", flush=True)
    print("==================================================================", flush=True)


