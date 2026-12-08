import pytest
from contextlib import closing

from database import initialize_database, get_connection
from knowledge_base import add_article, recommend_articles


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)
    return db_path


@pytest.fixture
def seeded_db(test_db):
    add_article(
        "Resolve Okta MFA login issues",
        "Identity",
        "Okta MFA login failure",
        "Verify identity and follow MFA recovery procedure.",
        db_path=test_db
    )

    add_article(
        "Troubleshoot Wi-Fi connectivity",
        "Network",
        "Wi-Fi internet connection failure",
        "Check network settings and DNS connectivity.",
        db_path=test_db
    )

    return test_db


def test_article_creation(test_db):
    article_id = add_article(
        "Password recovery",
        "Identity",
        "Forgot password",
        "Follow approved password recovery procedure.",
        db_path=test_db
    )

    assert article_id == 1


def test_article_persistence(seeded_db):
    with closing(get_connection(seeded_db)) as conn:
        articles = conn.execute(
            "SELECT * FROM knowledge_base"
        ).fetchall()

    assert len(articles) == 2


def test_recommendations(seeded_db):
    results = recommend_articles(
        "Okta MFA login failure",
        db_path=seeded_db
    )

    assert len(results) > 0
    assert results[0]["category"] == "Identity"


def test_category_filtering(seeded_db):
    results = recommend_articles(
        "Login failure",
        category="Identity",
        db_path=seeded_db
    )

    assert len(results) == 1
    assert results[0]["category"] == "Identity"


def test_relevance_ranking(seeded_db):
    results = recommend_articles(
        "Okta MFA login failure",
        db_path=seeded_db
    )

    assert len(results) == 2
    assert results[0]["relevance_score"] == 4
    assert results[1]["relevance_score"] == 1


def test_no_matching_articles(seeded_db):
    results = recommend_articles(
        "Bluetooth keyboard battery",
        db_path=seeded_db
    )

    assert results == []


def test_audit_logging(seeded_db):
    with closing(get_connection(seeded_db)) as conn:
        logs = conn.execute(
            "SELECT * FROM audit_logs WHERE action = ?",
            ("CREATE_ARTICLE",)
        ).fetchall()

    assert len(logs) == 2
    assert all(log["status"] == "Success" for log in logs)


@pytest.mark.parametrize("title,category,symptoms,resolution", [
    ("", "Identity", "Login failure", "Verify identity"),
    ("MFA issue", "", "Login failure", "Verify identity"),
    ("MFA issue", "Identity", "", "Verify identity"),
    ("MFA issue", "Identity", "Login failure", "")
])
def test_invalid_article(
    test_db, title, category, symptoms, resolution
):
    with pytest.raises(ValueError):
        add_article(
            title,
            category,
            symptoms,
            resolution,
            db_path=test_db
        )