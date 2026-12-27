import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException
from server import main


class PracticeTests(unittest.TestCase):
    def test_migrate_existing_book_and_trade(self):
        from core.migrations import upgrade_database
        from sqlalchemy.exc import IntegrityError
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.begin() as db:
            sql = db.exec_driver_sql
            sql('PRAGMA foreign_keys=ON')
            sql('CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)')
            sql('INSERT INTO schema_migrations VALUES (2)')
            sql('CREATE TABLE backtest_records (strategy_name TEXT, detail_data JSON)')
            sql('CREATE TABLE practice_books (id INTEGER PRIMARY KEY)')
            sql('INSERT INTO practice_books VALUES (1)')
            sql('CREATE TABLE practice_trades (id INTEGER PRIMARY KEY, request_id TEXT, book_id INTEGER, created_at TEXT, entry JSON, outcome JSON, pnl FLOAT)')
            row = (8, 'unique', 1, '2026-09-14', '{}', '{}', 4440)
            sql('INSERT INTO practice_trades VALUES (?,?,?,?,?,?,?)', row)
        self.assertEqual(upgrade_database(engine), 3)
        with engine.begin() as db:
            self.assertEqual(tuple(db.exec_driver_sql('SELECT * FROM practice_trades').one()), row)
            with self.assertRaises(IntegrityError):
                db.exec_driver_sql('UPDATE practice_trades SET book_id=999')

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        engine = create_engine(f'sqlite:///{Path(folder.name) / "practice.db"}')
        self.addCleanup(engine.dispose)
        for table in [main.PracticeBook, main.PracticeTrade]:
            table.__table__.create(engine)
        self.sessions = sessionmaker(bind=engine)
        self.order = main.PracticeOrder(symbol='JM2705', provider='tqsdk', strategy='C1',
            entry_time='2026-09-09 09:00', price=1580.5, side=-1, lots=1, tick=.5, request_id=uuid4())

    def test_persist_and_retry(self):
        with self.sessions() as db:
            book = main.practice_open(main.PracticeName(name='  九月  '), db)
            self.assertEqual(book, main.practice_open(main.PracticeName(name='九月'), db))
            other = main.practice_open(main.PracticeName(name='其他'), db)
            with self.assertRaises(HTTPException):
                main.practice_open(main.PracticeName(name='   '), db)
            with patch('core.practice.watch_position',return_value=dict(
                    multiplier=60,exit={'price':1506.5},events=[{'action':'结构止盈'}])) as sim:
                row = main.practice_append(book['id'],self.order,db)
                self.assertEqual(row, main.practice_append(book['id'],self.order,db))
                self.assertEqual(sim.call_count,1)
                self.assertEqual(row['pnl'],4440)
                with self.assertRaises(HTTPException):
                    main.practice_append(other['id'],self.order,db)
                second = self.order.model_copy(update=dict(request_id=uuid4(),side=1))
                self.assertEqual(main.practice_append(book['id'],second,db)['pnl'],-4440)
        with self.sessions() as db:
            self.assertEqual(len(main.practice_books(db)),2)
            self.assertEqual(main.practice_history(other['id'],db),[])
            rows = main.practice_history(book['id'],db)
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[-1]['outcome']['events'][0]['action'],'结构止盈')

    def test_refresh_open_trade_in_place(self):
        with self.sessions() as db:
            key = main.practice_open(main.PracticeName(name='A'), db)['id']
            first = dict(multiplier=60, exit=None, last=1581.5, updated='2026-09-09 10:00')
            last = dict(multiplier=60, exit={'price':1580.5}, updated='2026-09-14 11:00')
            with patch('core.practice.watch_position',side_effect=[first,last]):
                row = main.practice_append(key,self.order,db)
                self.assertEqual(row['pnl'],-60)
                for _ in range(2):
                    self.assertEqual(main.practice_refresh(key,row['id'],db)['pnl'],0)
            self.assertEqual(len(main.practice_history(key,db)),1)
