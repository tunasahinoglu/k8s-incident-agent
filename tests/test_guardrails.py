from langchain_core.messages import AIMessage

from agent.guardrails import UsageTracker, clean_tool_output, is_secret_name, redact, truncate


def test_truncate_keeps_short_text_unchanged():
    assert truncate("hello", 10) == "hello"


def test_truncate_keeps_start_by_default():
    result = truncate("a" * 50 + "END", 10)
    assert result.startswith("a" * 10)
    assert "43 characters cut" in result
    assert "END" not in result


def test_truncate_can_keep_the_end_for_logs():
    result = truncate("old" * 20 + "latest line", 11, keep="end")
    assert result.endswith("latest line")
    assert "characters cut" in result


def test_redact_hides_values_next_to_secret_names():
    text = 'PAYMENT_API_KEY=abc123 and password: hunter2 and token="quoted value"'
    cleaned = redact(text)
    assert "abc123" not in cleaned
    assert "hunter2" not in cleaned
    assert "quoted value" not in cleaned
    assert "PAYMENT_API_KEY=[REDACTED]" in cleaned


def test_redact_hides_url_credentials_and_bearer_tokens():
    cleaned = redact(
        "db postgresql://orders:orders-demo@orders-db:5432/orders, Authorization: Bearer abcdefgh12345"
    )
    assert "orders-demo" not in cleaned
    assert "abcdefgh12345" not in cleaned
    assert "orders-db:5432/orders" in cleaned


def test_redact_leaves_normal_text_alone():
    text = "payment 0.2.0 OOMKilled: memory limit 128Mi, exit code 137"
    assert redact(text) == text


def test_clean_tool_output_redacts_before_cutting():
    text = "x" * 20 + " password=supersecretvalue"
    assert "supersecretvalue" not in clean_tool_output(text, 30)


def test_is_secret_name():
    assert is_secret_name("PAYMENT_API_KEY")
    assert is_secret_name("db_password")
    assert not is_secret_name("PAYMENT_URL")


def test_usage_tracker_counts_tokens_and_cost():
    usage = UsageTracker(max_tokens=100)
    usage.add(
        AIMessage(content="", usage_metadata={"input_tokens": 60, "output_tokens": 10, "total_tokens": 70})
    )
    assert usage.total_tokens == 70
    assert not usage.exhausted
    usage.add(
        AIMessage(content="", usage_metadata={"input_tokens": 20, "output_tokens": 10, "total_tokens": 30})
    )
    assert usage.exhausted
    assert usage.cost_usd(1.0, 2.0) == (80 * 1.0 + 20 * 2.0) / 1_000_000


def test_usage_tracker_handles_missing_usage():
    usage = UsageTracker(max_tokens=100)
    usage.add(AIMessage(content="no usage reported"))
    assert usage.total_tokens == 0
