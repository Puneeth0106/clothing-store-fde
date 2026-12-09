"""Run the actual Pydantic AI tool loop against an in-memory catalog."""

import asyncio
from unittest.mock import AsyncMock

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from backend.chatbot import agent as shopping
from backend.chatbot import pipeline
from backend.routes.chatbot import read_router


@pytest.fixture
def catalog(monkeypatch):
    collection = mongomock.MongoClient().db.products
    collection.insert_many(
        [
            {
                "name": "Blue shirt",
                "category": "Men",
                "price": 1000,
                "image_data": "YQ==",
                "image_content_type": "image/png",
            },
            {"name": "Red shirt", "category": "women", "price": 900},
            {"name": "Blue jacket", "category": "men", "price": 5000},
            {"name": "Shirt.* literal", "category": "kids", "price": 0},
        ]
    )
    monkeypatch.setattr(shopping, "products_collection", collection)
    for name in ("is_prompt_injection", "violates_content_policy", "violates_output_policy"):
        monkeypatch.setattr(pipeline, name, AsyncMock(return_value=False))
    return collection


def model_for(filters):
    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_products", filters)])
        return ModelResponse(parts=[TextPart("Here are your results.")])

    return FunctionModel(model)


def test_actual_agent_tool_filters_serializes_and_returns_products(catalog):
    with shopping.agent.override(
        model=model_for(
            {
                "category": " men ",
                "keyword": "shirt",
                "min_price": 900,
                "max_price": 1200,
            }
        )
    ):
        result = asyncio.run(pipeline.run_chat("Men shirts from 900 to 1200"))
    assert result["type"] == "products"
    assert len(result["data"]) == 1
    product = result["data"][0]
    assert product["name"] == "Blue shirt"
    assert "_id" not in product and "image_data" not in product
    assert product["image"] == f"/products/{product['id']}/image"
    assert catalog.find_one({"name": "Blue shirt"})["image_data"] == "YQ=="


def test_literal_keyword_and_zero_price(catalog):
    with shopping.agent.override(model=model_for({"keyword": ".*", "max_price": 0})):
        result = asyncio.run(pipeline.run_chat("literal matching"))
    assert [p["name"] for p in result["data"]] == ["Shirt.* literal"]


def test_no_results_and_next_greeting_do_not_leak_previous_run(catalog):
    with shopping.agent.override(model=model_for({"category": "men"})):
        assert asyncio.run(pipeline.run_chat("men"))["type"] == "products"
    with shopping.agent.override(model=model_for({"keyword": "no-match"})):
        assert asyncio.run(pipeline.run_chat("nothing"))["data"] is None
    with shopping.agent.override(
        model=FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("Hello!")]))
    ):
        assert asyncio.run(pipeline.run_chat("hello")) == {
            "type": "text",
            "message": "Hello!",
            "data": None,
        }


def test_result_limit(catalog):
    catalog.insert_many(
        [{"name": f"Shirt {i}", "category": "men", "price": 100} for i in range(20)]
    )
    with shopping.agent.override(model=model_for({"category": "men"})):
        assert len(asyncio.run(pipeline.run_chat("men"))["data"]) == 8


@pytest.mark.parametrize(
    "filters",
    [
        {"min_price": -1},
        {"min_price": 2000, "max_price": 1000},
        {"category": "invalid"},
        {"max_price": True},
        {"min_price": 1.5},
        {"max_price": "1000"},
    ],
)
def test_invalid_tool_filters_do_not_query_catalog(catalog, monkeypatch, filters):
    from unittest.mock import Mock

    find = Mock(side_effect=AssertionError("Invalid query reached catalog"))
    monkeypatch.setattr(catalog, "find", find)
    with shopping.agent.override(model=model_for(filters)):
        result = asyncio.run(pipeline.run_chat("invalid filters"))
    assert result["data"] is None
    find.assert_not_called()


@pytest.mark.parametrize("message", [None, 12, [], {}, "x" * 4001])
def test_invalid_http_message_is_validation_error(catalog, message):
    app = FastAPI()
    app.include_router(read_router)
    with TestClient(app) as client:
        assert client.post("/chat", json={"message": message}).status_code == 422


def test_real_chat_route_with_actual_tool_loop(catalog):
    app = FastAPI()
    app.include_router(read_router)
    with shopping.agent.override(model=model_for({"category": "men", "max_price": 1200})):
        with TestClient(app) as client:
            result = client.post("/chat", json={"message": "men shirts"})
    assert result.status_code == 200
    assert result.json()["data"][0]["name"] == "Blue shirt"


def test_complete_pipeline_decodes_controlled_guard_responses(catalog, monkeypatch):
    from types import SimpleNamespace

    from backend.chatbot import guardrails

    for name in ("is_prompt_injection", "violates_content_policy", "violates_output_policy"):
        monkeypatch.setattr(pipeline, name, getattr(guardrails, name))

    async def guard_response(**kwargs):
        content = (
            "0.1"
            if kwargs["model"] == guardrails.PROMPT_GUARD_MODEL_NAME
            else ('{"violation":0,"category":null,"rationale":"Ordinary shopping"}')
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    create = AsyncMock(side_effect=guard_response)
    monkeypatch.setattr(guardrails.guardrail_client.chat.completions, "create", create)
    with shopping.agent.override(model=model_for({"category": "men", "max_price": 1200})):
        result = asyncio.run(pipeline.run_chat("men shirts"))
    assert result["data"][0]["name"] == "Blue shirt"
    assert create.await_count == 3


def test_concurrent_runs_keep_catalog_results_separate(catalog):
    def model(messages, info):
        if len(messages) == 1:
            category = next(
                part.content for part in messages[-1].parts if isinstance(part, UserPromptPart)
            )
            return ModelResponse(parts=[ToolCallPart("search_products", {"category": category})])
        return ModelResponse(parts=[TextPart("Here are your results.")])

    async def requests():
        return await asyncio.gather(pipeline.run_chat("men"), pipeline.run_chat("women"))

    with shopping.agent.override(model=FunctionModel(model)):
        men, women = asyncio.run(requests())
    assert {p["category"].lower() for p in men["data"]} == {"men"}
    assert {p["category"].lower() for p in women["data"]} == {"women"}


def test_later_empty_search_clears_earlier_products(catalog):
    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_products", {"category": "men"})])
        if len(messages) == 3:
            return ModelResponse(parts=[ToolCallPart("search_products", {"keyword": "no-match"})])
        return ModelResponse(parts=[TextPart("No products for the final search.")])

    with shopping.agent.override(model=FunctionModel(model)):
        assert asyncio.run(pipeline.run_chat("search twice"))["data"] is None


def test_agent_can_correct_invalid_filters(catalog):
    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_products", {"category": "other"})])
        if len(messages) == 3:
            return ModelResponse(parts=[ToolCallPart("search_products", {"category": "women"})])
        return ModelResponse(parts=[TextPart("Here are the results.")])

    with shopping.agent.override(model=FunctionModel(model)):
        result = asyncio.run(pipeline.run_chat("women"))
    assert [p["name"] for p in result["data"]] == ["Red shirt"]


def test_catalog_failure_returns_generic_reply(catalog, monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(catalog, "find", Mock(side_effect=RuntimeError("private database detail")))
    with shopping.agent.override(model=model_for({"category": "men"})):
        result = asyncio.run(pipeline.run_chat("men"))
    assert result["data"] is None
    assert "private database detail" not in result["message"]
