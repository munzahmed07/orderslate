from orderslate._dotenv import load_dotenv


def test_dotenv_loads_without_overriding(tmp_path, monkeypatch):
    monkeypatch.delenv("DOTENV_DISABLE", raising=False)
    for k in ("X_A", "X_B", "X_C", "X_EMPTY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("X_C", "shell")
    (tmp_path / ".env").write_text('# comment\nX_A=1\nexport X_B="two words"\nX_C=file\nX_EMPTY=\n')
    assert load_dotenv(tmp_path / ".env") == 2
    import os
    assert os.environ["X_A"] == "1" and os.environ["X_B"] == "two words" and os.environ["X_C"] == "shell"
    assert "X_EMPTY" not in os.environ
