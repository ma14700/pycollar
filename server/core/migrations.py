"""Versioned SQLite migrations for existing local archives."""
import json
from sqlalchemy import inspect, text

LATEST_VERSION = 3


def _practice_foreign_key(connection):
    schema = inspect(connection)
    if not schema.has_table('practice_trades'):
        return
    if any(key['constrained_columns'] == ['book_id'] and key['referred_table'] == 'practice_books'
           for key in schema.get_foreign_keys('practice_trades')):
        return
    sql = connection.exec_driver_sql
    if sql('SELECT 1 FROM practice_trades t LEFT JOIN practice_books b ON b.id=t.book_id '
           'WHERE b.id IS NULL LIMIT 1').first():
        raise RuntimeError('练习交易缺少对应记录，已取消迁移，请先核对练习数据')
    # SQLite requires a table rebuild for a new foreign key. Keep all IDs and JSON unchanged.
    sql('''CREATE TABLE practice_trades_v3 (
        id INTEGER PRIMARY KEY NOT NULL, request_id VARCHAR(36) NOT NULL UNIQUE,
        book_id INTEGER NOT NULL REFERENCES practice_books(id), created_at DATETIME NOT NULL,
        entry JSON NOT NULL, outcome JSON NOT NULL, pnl FLOAT NOT NULL)''')
    sql('INSERT INTO practice_trades_v3 SELECT id, request_id, book_id, created_at, entry, outcome, pnl FROM practice_trades')
    if sql('PRAGMA foreign_key_check(practice_trades_v3)').first():
        raise RuntimeError('练习交易外键校验未通过')
    sql('DROP TABLE practice_trades')
    sql('ALTER TABLE practice_trades_v3 RENAME TO practice_trades')
    sql('CREATE INDEX ix_practice_trades_book_id ON practice_trades(book_id)')


def schema_version(connection):
    if 'schema_migrations' not in inspect(connection).get_table_names():
        return 0
    return connection.execute(text('SELECT COALESCE(MAX(version), 0) FROM schema_migrations')).scalar_one()


def upgrade_database(engine):
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        version = schema_version(connection)
        if version > LATEST_VERSION:
            raise RuntimeError('数据库版本高于当前程序，请升级程序后再启动')
        if version == LATEST_VERSION:
            return version
        names = {column['name'] for column in inspect(connection).get_columns('backtest_records')}
        # Fixed SQL statements only; identifiers never come from a request.
        if 'strategy_name' not in names:
            connection.execute(text("ALTER TABLE backtest_records ADD COLUMN strategy_name VARCHAR DEFAULT 'TrendFollowingStrategy'"))
        if 'detail_data' not in names:
            connection.execute(text('ALTER TABLE backtest_records ADD COLUMN detail_data JSON'))
        connection.execute(text('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)'))
        connection.execute(text('INSERT OR IGNORE INTO schema_migrations (version) VALUES (1)'))
        if version < 2 and inspect(connection).has_table('simulation_records'):
            from .simulation_history import snapshot_summary
            columns = inspect(connection).get_columns('simulation_records')
            if not any(column['name'] == 'summary' for column in columns):
                connection.exec_driver_sql('ALTER TABLE simulation_records ADD COLUMN summary JSON')
            while True:
                rows = connection.exec_driver_sql(
                    'SELECT id, payload FROM simulation_records WHERE summary IS NULL LIMIT 100').all()
                if not rows:
                    break
                summaries = [(json.dumps(snapshot_summary(json.loads(payload))), key) for key, payload in rows]
                connection.exec_driver_sql('UPDATE simulation_records SET summary=? WHERE id=?', summaries)
        connection.execute(text('INSERT OR IGNORE INTO schema_migrations (version) VALUES (2)'))
        _practice_foreign_key(connection)
        connection.execute(text('INSERT INTO schema_migrations (version) VALUES (3)'))
        return LATEST_VERSION
