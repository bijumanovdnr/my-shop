"""Postgres for hosted DonWear, SQLite for local use."""
from contextlib import contextmanager
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
 id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, price BIGINT NOT NULL,
 sizes TEXT NOT NULL, colors TEXT NOT NULL, photo TEXT,
 active INTEGER NOT NULL DEFAULT 1, post TEXT NOT NULL DEFAULT 'off',
 post_at BIGINT NOT NULL DEFAULT 0, post_id BIGINT, source BIGINT UNIQUE,
 category TEXT NOT NULL DEFAULT 'boshqa');
CREATE TABLE IF NOT EXISTS orders (
 id BIGSERIAL PRIMARY KEY, uid BIGINT NOT NULL, product BIGINT NOT NULL,
 title TEXT NOT NULL, price BIGINT NOT NULL, size TEXT NOT NULL, color TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'yangi', nonce BIGINT NOT NULL,
 quantity INTEGER NOT NULL DEFAULT 1, created BIGINT NOT NULL DEFAULT 0, completed BIGINT NOT NULL DEFAULT 0, actual_cost BIGINT, UNIQUE(uid, nonce));
ALTER TABLE orders ADD COLUMN IF NOT EXISTS created BIGINT NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS completed BIGINT NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS actual_cost BIGINT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment_at BIGINT NOT NULL DEFAULT 0;
ALTER TABLE products ADD COLUMN IF NOT EXISTS paused INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS telegram_inbox (
 update_id BIGINT PRIMARY KEY, payload TEXT, received BIGINT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, retry_at BIGINT NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS telegram_inbox_pending ON telegram_inbox(received,update_id) WHERE payload IS NOT NULL;
CREATE INDEX IF NOT EXISTS orders_uid_id ON orders(uid,id);
CREATE TABLE IF NOT EXISTS drafts (
 uid BIGINT PRIMARY KEY, product BIGINT NOT NULL, step TEXT NOT NULL,
 size TEXT, color TEXT, nonce BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS web_drafts (
 uid BIGINT PRIMARY KEY, nonce BIGINT NOT NULL, items TEXT NOT NULL, created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS web_receipts (
 uid BIGINT NOT NULL, nonce BIGINT NOT NULL, ids TEXT NOT NULL, PRIMARY KEY(uid, nonce));
"""

class Postgres:
    def __init__(self, url):
        self.url = url
        self.conn = None
        self.transactions = []

    def connect(self):
        import psycopg
        from psycopg.rows import dict_row
        if self.conn is None or self.conn.closed:
            if self.transactions:
                raise RuntimeError("Lost database transaction")
            self.conn = psycopg.connect(self.url, autocommit=True, row_factory=dict_row,
                                        prepare_threshold=None, connect_timeout=12)
        return self.conn

    def initialize(self):
        with self:
            self.connect().execute(SCHEMA)

    def execute(self, sql, params=()):
        return self.connect().execute(sql.replace("?", "%s"), params or None)

    def __enter__(self):
        tx = self.connect().transaction()
        tx.__enter__()
        self.transactions.append(tx)
        return self

    def __exit__(self, *args):
        return self.transactions.pop().__exit__(*args)

    def close(self):
        if self.conn is not None:
            self.conn.close()

@contextmanager
def catalog_reader(uri, url):
    if url:
        import psycopg
        db = Postgres(url)
        try:
            with db:
                db.execute("SET TRANSACTION READ ONLY")
                yield db
        except psycopg.Error:
            raise sqlite3.OperationalError("Catalog temporarily unavailable") from None
        finally:
            db.close()
    else:
        db = sqlite3.connect(uri, uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

