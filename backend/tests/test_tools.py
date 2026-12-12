from pydantic import BaseModel, Field

from app.agent.tools import registry


class EchoArgs(BaseModel):
    text: str = Field(description="what to echo")


@registry.tool("echo_test", "Echo text back.", "test", EchoArgs)
def _echo(ctx, args: EchoArgs):
    return {"echo": args.text}


def test_spec_is_plain_json_schema():
    spec = registry.get_tool("echo_test").spec()
    assert spec.parameters["type"] == "object"
    assert "text" in spec.parameters["properties"]
    assert "title" not in spec.parameters


def test_invalid_args_return_error_not_exception():
    out = registry.execute(None, "echo_test", {"wrong": 1})
    assert not out.ok and "Invalid arguments" in out.error


def test_injected_fault():
    out = registry.execute(None, "echo_test", {"text": "hi"}, fault_check=lambda n: {"error": "down"})
    assert not out.ok and "injected" in out.error


def test_ok():
    out = registry.execute(None, "echo_test", {"text": "hi"})
    assert out.ok and out.data == {"echo": "hi"}


def test_tool_schemas_keep_fields_named_title():
    """Gemini rejects a schema whose 'required' names a property that is missing ("title" was once stripped as if it
    were the JSON-Schema keyword)."""
    from app.agent.tools import registry

    def check(name, node):
        if isinstance(node, dict):
            props = node.get("properties", {})
            for r in node.get("required", []):
                assert r in props, f"{name}: required '{r}' missing from properties"
            for v in props.values():
                check(name, v)
            for k in ("items",):
                if k in node:
                    check(name, node[k])
            for v in node.get("anyOf", []):
                check(name, v)

    specs = {n: t.spec().parameters for n, t in registry.all_tools().items()}
    assert any("title" in p.get("properties", {}) for p in specs.values())
    for n, p in specs.items():
        check(n, p)
