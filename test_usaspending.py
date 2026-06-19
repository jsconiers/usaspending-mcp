"""Offline tests for the USAspending MCP (no network required)."""
import asyncio
import usaspending_mcp as u


def test_resolve_codes():
    assert u._resolve_codes("contracts", None) == ["A", "B", "C", "D"]
    assert u._resolve_codes("grants", None) == ["02", "03", "04", "05"]
    assert u._resolve_codes(None, ["A"]) == ["A"]          # explicit wins
    assert set(u._resolve_codes("all", None)) == set(u._all_award_codes())
    try:
        u._resolve_codes("nonsense", None)
        assert False, "expected USAError"
    except u.USAError:
        pass
    print("  test_resolve_codes: OK")


def test_build_filters():
    f = u._build_filters(recipient="Boeing", agency="Department of Defense",
                         codes=["A", "B", "C", "D"], start_date="2024-10-01", end_date="2025-09-30")
    assert f["award_type_codes"] == ["A", "B", "C", "D"]
    assert f["recipient_search_text"] == ["Boeing"]
    assert f["agencies"][0]["name"] == "Department of Defense"
    assert f["time_period"][0]["start_date"] == "2024-10-01"
    # default time period when dates omitted
    f2 = u._build_filters(codes=["A"])
    assert f2["time_period"][0]["start_date"] == "2008-01-01"
    # no time period when include_time False
    f3 = u._build_filters(codes=["A"], include_time=False)
    assert "time_period" not in f3
    print("  test_build_filters: OK")


def test_cache_key():
    k1 = u._ckey("POST", "/x/", {"a": 1, "b": 2})
    k2 = u._ckey("POST", "/x/", {"b": 2, "a": 1})
    assert k1 == k2, "cache key should be order-independent"
    print("  test_cache_key: OK")


def test_tools_registered():
    names = {t.name for t in asyncio.run(u.mcp.list_tools())}
    expected = {
        "usaspending_status", "list_agencies", "search_awards", "award_count",
        "award_details", "top_recipients", "spending_by_category",
        "recipient_search", "recipient_details", "spending_by_geography",
    }
    missing = expected - names
    assert not missing, f"missing tools: {missing}"
    print(f"  test_tools_registered: OK ({len(names)} tools)")


if __name__ == "__main__":
    print("Running USAspending MCP offline tests...")
    test_resolve_codes()
    test_build_filters()
    test_cache_key()
    test_tools_registered()
    print("ALL TESTS PASSED")
