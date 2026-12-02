from tools.registry import execute_tool
from security.permissions import is_tool_allowed

def test_unknown_tool_is_rejected():
    assert execute_tool("run_powershell", {"command": "whoami"})["ok"] is False

def test_unlisted_application_is_rejected():
    assert execute_tool("open_application", {"application": "cmd"})["ok"] is False

def test_extra_arguments_are_rejected():
    result = execute_tool("open_application", {"application": "notepad", "command": "x"})
    assert result["ok"] is False

def test_system_status_fields():
    result = execute_tool("get_system_status", {})
    assert result["ok"] is True
    assert "cpu_usage_percent" in result
    assert "ram_usage_percent" in result

def test_registered_tool_is_blocked_when_not_permitted(monkeypatch):
    # Simulate a tool that is registered but removed from the allowlist
    monkeypatch.setattr("tools.registry.is_tool_allowed", lambda name: False)
    result = execute_tool("get_system_status", {})
    assert result["ok"] is False
    assert "not permitted" in result["message"]

def test_permission_allowlist():
    assert is_tool_allowed("open_application")
    assert is_tool_allowed("get_system_status")
    assert not is_tool_allowed("run_powershell")
