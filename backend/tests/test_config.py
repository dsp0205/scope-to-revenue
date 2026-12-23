from scope_to_revenue.config import Settings


def test_database_url_strips_pasted_newline() -> None:
    settings = Settings(database_url="postgresql://u:p@host/postg\nres?sslmode=require")
    assert settings.database_url == "postgresql://u:p@host/postgres?sslmode=require"


def test_database_url_strips_crlf_and_tab_and_outer_space() -> None:
    settings = Settings(
        database_url="  postgresql://u:p@host/db?sslmode=require\r\n",
        dbos_system_database_url="\tpostgresql://u:p@host/dbos_system\n",
    )
    assert settings.database_url == "postgresql://u:p@host/db?sslmode=require"
    assert settings.dbos_system_database_url == "postgresql://u:p@host/dbos_system"


def test_database_url_untouched_when_clean() -> None:
    url = "postgresql://u:p@host:5432/postgres?sslmode=require"
    assert Settings(database_url=url).database_url == url
