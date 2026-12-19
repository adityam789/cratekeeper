import time

from cratekeeper import config, db


def add_track(conn, fetched_at):
    conn.execute(
        "INSERT INTO tracks VALUES ('t1','k','Song','Artist',2020,1000,NULL,?)", [fetched_at]
    )
    conn.execute("INSERT INTO library_items VALUES ('liked','t1',NULL,'r')")
    conn.execute("INSERT INTO sync_state VALUES ('liked','r',1,1,NULL,?)", [fetched_at])


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_reopening_keeps_fresh_data(tmp_path):
    path = tmp_path / "x.db"
    add_track(db.connect(path), time.time())
    assert count(db.connect(path), "library_items") == 1


def test_old_spotify_data_expires_and_forces_a_resync(tmp_path):
    path = tmp_path / "x.db"
    add_track(db.connect(path), time.time() - 31 * db.DAY)
    conn = db.connect(path)
    assert [count(conn, t) for t in ("tracks", "library_items", "sync_state")] == [0, 0, 0]


def test_client_id_comes_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.setenv("CRATEKEEPER_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("# note\nSPOTIFY_CLIENT_ID='abc'\n")
    assert config.client_id() == "abc"
