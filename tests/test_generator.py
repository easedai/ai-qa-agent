from app.generator import analyse_gaps, generate, generate_demo


def test_demo_generates_structured_cases_for_login():
    result = generate_demo(
        feature="User login",
        requirement="Registered users log in with email and password. Invalid password shows an error.",
        criteria_text="- Valid credentials log the user in\n- Account locks after 5 failed attempts",
        test_types=["functional", "negative", "security"],
        max_cases=20,
    )
    assert result.engine == "demo"
    assert result.test_cases
    titles = " ".join(c.title.lower() for c in result.test_cases)
    assert "valid credentials" in titles or "valid" in titles
    assert any(c.type == "security" for c in result.test_cases)
    for case in result.test_cases:
        assert case.id.startswith("TC-")
        assert case.steps
        assert case.expected_result
        assert case.priority in {"High", "Medium", "Low"}


def test_max_cases_and_type_filter_are_respected():
    result = generate_demo(
        feature="Search",
        requirement="Users search products by keyword and see relevant results.",
        criteria_text="Exact keyword returns matching products",
        test_types=["functional"],
        max_cases=3,
    )
    assert len(result.test_cases) <= 3
    assert all(c.type == "functional" for c in result.test_cases)


def test_payment_domain_cases_are_included():
    result = generate(
        feature="Checkout payment",
        requirement="Customers pay by card at checkout; declined payment shows an error.",
        criteria_text="Valid card confirms the order",
        test_types=["functional", "negative", "security", "boundary"],
        max_cases=20,
        engine="demo",
    )
    titles = " ".join(c.title.lower() for c in result.test_cases)
    assert "declined" in titles
    assert "duplicate charge" in titles


def test_gap_analysis_flags_vague_and_missing_criteria():
    gaps = analyse_gaps("The page should load fast and be user-friendly.", [])
    joined = " ".join(gaps).lower()
    assert "vague" in joined
    assert "acceptance criteria" in joined


def test_ids_are_unique_and_sequential():
    result = generate_demo("Cart", "Users add items to a cart and change quantities.",
                           "Quantity can be updated", ["functional", "boundary", "ui"], 20)
    ids = [c.id for c in result.test_cases]
    assert ids == [f"TC-{i:03d}" for i in range(1, len(ids) + 1)]
