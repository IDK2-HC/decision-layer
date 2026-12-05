"""Use the private MCP dispatch for HTTP-shaped execution contract tests."""

from fastapi.testclient import TestClient

from decision_layer.api.agent import agent_dispatch


class AgentTestClient(TestClient):
    def __init__(self, app, *args, **kwargs):
        dispatch = agent_dispatch(app)
        dispatch.state = app.state
        super().__init__(dispatch, *args, **kwargs)
