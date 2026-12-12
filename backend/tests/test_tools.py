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
