from core.config import DEFAULT_DB_PATH, DEFAULT_USER_ID, PROJECT_ROOT, load_settings


def test_defaults_when_environment_is_empty() -> None:
    settings = load_settings({})
    assert settings.faceit_api_key == ""
    assert settings.db_path == DEFAULT_DB_PATH
    assert settings.user_id == DEFAULT_USER_ID


def test_values_are_read_and_stripped() -> None:
    settings = load_settings(
        {"FACEIT_API_KEY": " key ", "FACEIT_NICKNAME": "nick", "USER_ID": "me"}
    )
    assert settings.faceit_api_key == "key"
    assert settings.faceit_nickname == "nick"
    assert settings.user_id == "me"


def test_relative_db_path_is_relative_to_project_root() -> None:
    assert load_settings({"DB_PATH": "data/other.sqlite"}).db_path == (
        PROJECT_ROOT / "data" / "other.sqlite"
    )


def test_secrets_are_not_in_repr() -> None:
    text = repr(
        load_settings(
            {
                "FACEIT_API_KEY": "s3cret-a",
                "LEETIFY_API_KEY": "s3cret-b",
                "SUUNTO_PASSWORD": "s3cret-c",
            }
        )
    )
    assert "s3cret" not in text


def test_suunto_totp_constants_are_read_and_hidden_from_repr() -> None:
    settings = load_settings(
        {
            "SUUNTO_TOTP_PART1": "p1-secret",
            "SUUNTO_TOTP_PART2": "p2-secret",
            "SUUNTO_TOTP_XOR_KEY": "xor-secret",
        }
    )
    assert (settings.suunto_totp_part1, settings.suunto_totp_xor_key) == ("p1-secret", "xor-secret")
    assert "secret" not in repr(settings)


def test_suunto_is_off_unless_enabled() -> None:
    assert load_settings({}).suunto_enabled is False
    assert load_settings({"SUUNTO_ENABLED": "false"}).suunto_enabled is False
    assert load_settings({"SUUNTO_ENABLED": " True "}).suunto_enabled is True
    assert load_settings({"SUUNTO_ENABLED": "1"}).suunto_enabled is True
