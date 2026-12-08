import re
from contextlib import closing
from database import get_connection, DB_PATH


def add_article(title, category, symptoms, resolution,
                db_path=DB_PATH):

    if not all(value.strip() for value in [
        title, category, symptoms, resolution
    ]):
        raise ValueError("All article fields are required.")

    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.execute("""
                INSERT INTO knowledge_base (
                    title, category, symptoms, resolution
                )
                VALUES (?, ?, ?, ?)
            """, (title, category, symptoms, resolution))

            article_id = cursor.lastrowid

            conn.execute("""
                INSERT INTO audit_logs (
                    actor, action, resource, status, details
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "Knowledge Base Engine",
                "CREATE_ARTICLE",
                f"Article #{article_id}",
                "Success",
                title
            ))

    return article_id


def tokenize(text):
    stop_words = {
        "a", "an", "the", "is", "to", "and",
        "of", "in", "with", "for", "my", "i"
    }

    return set(re.findall(r"\b\w+\b", text.lower())) - stop_words


def recommend_articles(query, category=None,
                       db_path=DB_PATH):

    query_words = tokenize(query)

    with closing(get_connection(db_path)) as conn:
        if category:
            articles = conn.execute("""
                SELECT * FROM knowledge_base
                WHERE category = ?
            """, (category,)).fetchall()
        else:
            articles = conn.execute("""
                SELECT * FROM knowledge_base
            """).fetchall()

    recommendations = []

    for article in articles:
        article_words = tokenize(
            f"{article['title']} {article['symptoms']}"
        )

        matched_words = query_words & article_words
        score = len(matched_words)

        if score > 0:
            result = dict(article)
            result["relevance_score"] = score
            recommendations.append(result)

    recommendations.sort(
        key=lambda item: item["relevance_score"],
        reverse=True
    )

    return recommendations[:3]


if __name__ == "__main__":
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from database import initialize_database

    with TemporaryDirectory() as temp_dir:
        test_db = Path(temp_dir) / "test.db"
        initialize_database(test_db)

        add_article(
            "Resolve Okta MFA login issues",
            "Identity",
            "Okta login failure MFA locked account",
            "Verify employee identity, check account status "
            "and follow the approved MFA recovery procedure.",
            db_path=test_db
        )

        add_article(
            "Troubleshoot MacBook Wi-Fi connectivity",
            "Network",
            "MacBook wifi internet connection failure",
            "Check network settings, reconnect to Wi-Fi "
            "and verify DNS connectivity.",
            db_path=test_db
        )

        results = recommend_articles(
            "Okta MFA login failure",
            db_path=test_db
        )

        print("Knowledge base engine initialized.")
        print("-" * 40)

        for article in results:
            print(f"Recommended: {article['title']}")
            print(f"Category: {article['category']}")
            print(f"Relevance score: {article['relevance_score']}")
            print(f"Resolution: {article['resolution']}")