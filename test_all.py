import asyncio
import json
from memory.db import init_db
from memory.retrieval import add_episode, search_episodes, set_preference, get_preferences
from credentials.vault import store_secret, get_secret
from credentials.manager import resolve_secrets_in_params
from orchestrator.task_graph import TaskGraphExecutor

async def run_tests():
    print("=== STARTING AGENTOS COMPONENT TESTS ===")

    # 1. Database Initialization
    print("\n[Test 1] Initializing SQLite Memory Database...")
    init_db()

    # 2. Keyring Secrets Vault test
    print("\n[Test 2] Testing Secrets Vault...")
    try:
        store_secret("test_service", "default_user", "top_secret_auth_code_999")
        password = get_secret("test_service", "default_user")
        print(f" -> Secret retrieved: {password}")
        assert password == "top_secret_auth_code_999"
        print(" -> Vault Test Passed.")
    except Exception as e:
        print(f" -> Vault Test Failed: {e}")

    # 3. Vector Database / sqlite-vec search test
    print("\n[Test 3] Testing Local Vector Episodic Memory...")
    try:
        add_episode("I messaged Mom that I'll be late for dinner", "text_contact", "success")
        add_episode("I prepared for a system design coding interview in the study room", "complex_chore", "success")

        print(" -> Searching for similar episodes to 'running late'...")
        matches = search_episodes("running late", k=1)
        print(f" -> Found match: '{matches[0]['text']}' (distance: {matches[0]['distance']:.4f})")
        assert len(matches) > 0
        print(" -> Vector Memory Test Passed.")
    except Exception as e:
        print(f" -> Vector Memory Test Failed: {e}")

    # 4. JIT Secrets Resolution & Approval test
    print("\n[Test 4] Testing JIT Secrets Resolution & Handshake...")
    try:
        params_with_reference = {
            "token": "credential_key:test_service",
            "number": "+123456789"
        }
        print(" -> Resolving credentials JIT. Type 'approve' when prompted...")
        resolved = resolve_secrets_in_params(params_with_reference)
        print(f" -> Resolved params: {resolved}")
        assert resolved["token"] == "top_secret_auth_code_999"
        print(" -> JIT Secrets Test Passed.")
    except Exception as e:
        print(f" -> JIT Secrets Test Failed: {e}")

    # 5. Async DAG Task Graph Execution test
    print("\n[Test 5] Testing Topological DAG Task Execution...")
    try:
        config = {
            "adb_path": "d:/platform-tools/adb.exe",
            "server_host": "localhost",
            "server_port": 8085
        }
        executor = TaskGraphExecutor(config)

        task_json = {
            "task_id": "late_text_graph_01",
            "steps": [
                {
                    "step_id": 1,
                    "platform": "windows",
                    "action": "run_powershell",
                    "target": "echo 'Process started'",
                    "params": {
                        "script": "Write-Output 'Process started'"
                    },
                    "depends_on": []
                },
                {
                    "step_id": 2,
                    "platform": "windows",
                    "action": "run_powershell",
                    "target": "echo 'Step 2 completed'",
                    "params": {
                        "script": "Write-Output 'Step 2 completed'"
                    },
                    "depends_on": [1]
                }
            ]
        }

        success = await executor.execute_graph(task_json)
        print(f" -> DAG execution status: {success}")
        assert success == True
        print(" -> DAG Executor Test Passed.")
    except Exception as e:
        print(f" -> DAG Executor Test Failed: {e}")

    print("\n=== ALL COMPONENT TESTS COMPLETED ===")

if __name__ == "__main__":
    asyncio.run(run_tests())
