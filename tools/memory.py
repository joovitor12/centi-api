import json
from os import getenv
from pathlib import Path
from typing import Any, Dict, Union

from mem0.client.main import MemoryClient

from db.session import data_dir

from agno.run import RunContext
from agno.tools.mem0 import Mem0Tools
from agno.utils.log import log_debug, log_error, log_warning

MEMORY_INSTRUCTIONS = (
    "Mem0 is Centi's long-term memory. "
    "Search it when a stored preference or personal fact would help. "
    "Store durable facts the user states, such as preferences, constraints, and people. "
    "Do not store one-off details that belong only to the current conversation. "
    "Confirm with the user before deleting all memories."
)


def local_mem0_config(data_dir: Path) -> Dict[str, Any]:
    """Local Mem0 store. Fact extraction and embeddings go through OpenRouter."""
    return {
        "history_db_path": str(data_dir / "mem0_history.db"),
        "llm": {
            "provider": "openai",
            "config": {
                "model": getenv("MEM0_MODEL", "openai/gpt-4.1-mini"),
                "temperature": 0.1,
            },
        },
        "embedder": {
            "provider": "openai",
            "config": {
                "model": "openai/text-embedding-3-small",
                "api_key": getenv("OPENROUTER_API_KEY"),
                "openai_base_url": "https://openrouter.ai/api/v1",
            },
        },
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": "centi",
                "path": str(data_dir / "mem0"),
                "on_disk": True,
            },
        },
    }


class CentiMem0Tools(Mem0Tools):
    """Mem0 tools whose reads use the entity filters the current client requires."""

    def __init__(self, instructions: str = MEMORY_INSTRUCTIONS, **kwargs: Any):
        super().__init__(instructions=instructions, **kwargs)

    def add_memory(self, run_context: RunContext, content: Union[str, Dict[str, str]]) -> str:
        """Add facts to the user's memory.

        Args:
            content (Union[str, Dict[str, str]]): The facts that should be stored. Example: "I prefer morning meetings".
        Returns:
            str: JSON-encoded Mem0 response or an error message.
        """
        resolved_user_id = self._get_user_id("add_memory", run_context=run_context)
        if resolved_user_id.startswith("Error in add_memory:"):
            return resolved_user_id
        try:
            if isinstance(content, dict):
                log_debug("Wrapping dict message into content string")
                content = json.dumps(content)
            elif not isinstance(content, str):
                content = str(content)
            messages = [{"role": "user", "content": content}]
            if isinstance(self.client, MemoryClient):
                result = self.client.add(messages, filters={"user_id": resolved_user_id}, infer=self.infer)
            else:
                result = self.client.add(messages, user_id=resolved_user_id, infer=self.infer)
            return json.dumps(result)
        except Exception as error:
            log_error(f"Error adding memory: {error}")
            return f"Error adding memory: {error}"

    def search_memory(self, run_context: RunContext, query: str) -> str:
        """Semantic search for a query across the user's stored memories.

        Args:
            query (str): What to look for in memory.
        Returns:
            str: JSON list of matching memories or an error message.
        """
        resolved_user_id = self._get_user_id("search_memory", run_context=run_context)
        if resolved_user_id.startswith("Error in search_memory:"):
            return resolved_user_id
        try:
            results = self.client.search(query=query, filters={"user_id": resolved_user_id})
            return json.dumps(_memory_list(results, "search"))
        except Exception as error:
            log_error(f"Error searching memory: {error}")
            return f"Error searching memory: {error}"

    def get_all_memories(self, run_context: RunContext) -> str:
        """Return all memories for the current user as a JSON string."""
        resolved_user_id = self._get_user_id("get_all_memories", run_context=run_context)
        if resolved_user_id.startswith("Error in get_all_memories:"):
            return resolved_user_id
        try:
            results = self.client.get_all(filters={"user_id": resolved_user_id})
            return json.dumps(_memory_list(results, "get_all"))
        except Exception as error:
            log_error(f"Error getting all memories: {error}")
            return f"Error getting all memories: {error}"

    def delete_all_memories(self, run_context: RunContext) -> str:
        """Delete all memories associated with the current user."""
        resolved_user_id = self._get_user_id("delete_all_memories", run_context=run_context)
        if resolved_user_id.startswith("Error in delete_all_memories:"):
            log_error(resolved_user_id)
            return f"Error deleting all memories: {resolved_user_id}"
        try:
            if isinstance(self.client, MemoryClient):
                self.client.delete_all(filters={"user_id": resolved_user_id})
            else:
                self.client.delete_all(user_id=resolved_user_id)
            return f"Successfully deleted all memories for user_id: {resolved_user_id}."
        except Exception as error:
            log_error(f"Error deleting all memories: {error}")
            return f"Error deleting all memories: {error}"


def build_memory() -> CentiMem0Tools:
    api_key = getenv("MEM0_API_KEY")
    return CentiMem0Tools(
        api_key=api_key,
        config=None if api_key else local_mem0_config(data_dir()),
        user_id=getenv("MEM0_USER_ID", "centi"),
    )


def search_facts(query: str, limit: int = 3) -> list[str]:
    """Facts already stored about a meeting, using the memory client the agent owns."""
    text = " ".join(query.split())
    if not text:
        return []
    tool = _existing_memory_tool()
    user_id = tool.user_id or getenv("MEM0_USER_ID", "centi")
    results = tool.client.search(query=text, filters={"user_id": user_id}, top_k=limit, threshold=0.3)
    facts: list[str] = []
    for row in _memory_list(results, "search"):
        raw = row.get("memory") or row.get("text") or "" if isinstance(row, dict) else str(row)
        fact = " ".join(str(raw).split())
        if not fact or fact in facts:
            continue
        facts.append(fact[:180])
        if len(facts) == limit:
            break
    return facts


def _existing_memory_tool() -> CentiMem0Tools:
    from agents.centi import centi

    for tool in centi.tools:
        if isinstance(tool, CentiMem0Tools):
            return tool
    raise RuntimeError("Centi has no memory tool")


def _memory_list(results: Any, source: str) -> list:
    if isinstance(results, dict) and "results" in results:
        return results.get("results", [])
    if isinstance(results, list):
        return results
    log_warning(f"Unexpected return type from mem0.{source}: {type(results)}. Returning empty list.")
    return []
