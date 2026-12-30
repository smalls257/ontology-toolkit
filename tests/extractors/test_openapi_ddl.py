"""Tests for OpenAPI 3.x, SQL DDL, and Protobuf extractors."""

from __future__ import annotations

import json
from pathlib import Path

from ontology_toolkit.domain.result import Err, Ok
from ontology_toolkit.extractors import extract_ddl_and_proto_facts, extract_openapi_facts


def test_extract_openapi_yaml_routes_and_dto_fields(tmp_path: Path) -> None:
    spec_file = tmp_path / "openapi.yaml"
    spec_file.write_text(
        """
openapi: 3.0.3
paths:
  /orders:
    post:
      summary: Create order
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                customer_id:
                  type: string
                  description: Owning customer
      responses:
        "201":
          description: Created
          content:
            application/json:
              schema:
                type: object
                properties:
                  order_id:
                    type: string
                    description: Generated order ID
components:
  schemas:
    OrderSummary:
      type: object
      properties:
        total_cents:
          type: integer
          description: Total in cents
""",
        encoding="utf-8",
    )

    res = extract_openapi_facts(spec_file, context="orders", repo_name="orders-svc")
    assert isinstance(res, Ok)
    facts = res.value

    routes = [f for f in facts if f.kind == "api_route"]
    assert len(routes) == 1
    assert routes[0].target == "POST /orders"
    assert routes[0].metadata["summary"] == "Create order"

    fields = [f for f in facts if f.kind == "dto_field"]
    assert {(f.target, f.metadata["route_or_schema"], f.metadata["description"]) for f in fields} == {
        ("customer_id", "POST /orders", "Owning customer"),
        ("order_id", "POST /orders", "Generated order ID"),
        ("total_cents", "OrderSummary", "Total in cents"),
    }


def test_extract_openapi_json_and_error_cases(tmp_path: Path) -> None:
    json_file = tmp_path / "openapi.json"
    json_file.write_text(
        json.dumps({"openapi": "3.1.0", "paths": {"/health": {"get": {"summary": "Health"}}}}),
        encoding="utf-8",
    )
    ok_res = extract_openapi_facts(json_file, context="orders")
    assert isinstance(ok_res, Ok)
    assert ok_res.value[0].target == "GET /health"

    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("just_a_list:\n  - a\n", encoding="utf-8")
    err_res = extract_openapi_facts(bad_file, context="orders")
    assert isinstance(err_res, Err)
    assert err_res.code == "invalid_openapi"


def test_extract_ddl_and_proto_facts(tmp_path: Path) -> None:
    sql_file = tmp_path / "001_init.sql"
    sql_file.write_text(
        "CREATE TABLE IF NOT EXISTS public.orders (id UUID PRIMARY KEY);\n"
        "CREATE TABLE order_items (id UUID PRIMARY KEY);\n",
        encoding="utf-8",
    )
    ddl_facts = extract_ddl_and_proto_facts(sql_file, context="orders", repo_name="orders-svc")
    assert [(f.kind, f.target, f.provenance.line_number) for f in ddl_facts] == [
        ("table_ddl", "postgres://public.orders", 1),
        ("table_ddl", "postgres://order_items", 2),
    ]

    proto_file = tmp_path / "events.proto"
    proto_file.write_text(
        'syntax = "proto3";\nmessage OrderPlaced {\n  string order_id = 1;\n}\nmessage OrderCancelled {}\n',
        encoding="utf-8",
    )
    proto_facts = extract_ddl_and_proto_facts(proto_file, context="orders", repo_name="orders-svc")
    assert [(f.kind, f.target, f.provenance.line_number) for f in proto_facts] == [
        ("event_schema", "Orders::OrderPlaced", 2),
        ("event_schema", "Orders::OrderCancelled", 5),
    ]

    checkout_proto = tmp_path / "checkout.proto"
    checkout_proto.write_text('syntax = "proto3";\nmessage PaymentAuthorized {}\n', encoding="utf-8")
    checkout_facts = extract_ddl_and_proto_facts(checkout_proto, context="checkout", repo_name="checkout-svc")
    assert [(f.kind, f.target) for f in checkout_facts] == [
        ("event_schema", "Checkout::PaymentAuthorized"),
    ]
