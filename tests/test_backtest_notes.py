import unittest
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from server import main


class BacktestNoteTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        main.BacktestNote.__table__.create(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.note_id = uuid4()
        self.payload = {
            'content': '  等待回踩  ',
            'snapshot': {
                'symbol': 'JM2701', 'period': '5', 'data_provider': 'gm', 'data_source': 'main',
                'candles': [{'date': '2026-11-20 09:00:00', 'ohlc': [100, 104, 99, 108]},
                            {'date': '2026-11-20 09:05:00', 'ohlc': [104, 103, 102, 106]}],
                'indicators': {'qk': 6.5, 'qk_count': 2, 'ma20': 103, 'dif': -0.25, 'ma144': None},
                'position': {'direction': 1, 'size': 2, 'price': 101, 'stop_price': 99, 'unrealized': 240},
            },
        }

    def test_snapshot_persists_and_retries_keep_one_record(self):
        payload = main.BacktestNotePayload(**self.payload)
        main.put_backtest_note(self.note_id, payload, self.db)
        original = main.get_backtest_note(self.note_id, self.db)
        main.put_backtest_note(self.note_id, payload, self.db)
        result = main.list_backtest_notes(page=1, db=self.db)
        self.assertEqual(result['total'], 1)
        summary, = result['items']
        self.assertEqual(summary['created_at'], original['created_at'])
        self.assertEqual((summary['symbol'], summary['period'], summary['close'], summary['qk']), ('JM2701', '5', 103, 6.5))
        self.assertEqual(summary['candle_time'], '2026-11-20 09:05:00')
        self.assertEqual(original['content'], '等待回踩')
        self.assertEqual(original['snapshot']['candles'], self.payload['snapshot']['candles'])
        self.assertEqual(original['snapshot']['position']['unrealized'], 240)
        self.assertEqual(main.list_backtest_notes(page=2, db=self.db)['items'], [])

    def test_invalid_or_missing_note(self):
        with self.assertRaises(ValidationError):
            main.BacktestNotePayload(**{**self.payload, 'content': '  '})
        with self.assertRaises(HTTPException) as error:
            main.get_backtest_note(self.note_id, self.db)
        self.assertEqual(error.exception.status_code, 404)

    def test_chart_snapshots_keep_their_indicator_series(self):
        charts = {'daily': {'dates': ['2026-11-20'], 'ohlc': [[100,104,99,108]],
                  'ma20': [103], 'ma55': [None], 'ma144': [None], 'dif': [0.3], 'dea': [0.2], 'macd': [0.2]}}
        snapshot = {**self.payload['snapshot'], 'charts': charts}
        payload = main.BacktestNotePayload(**{**self.payload, 'snapshot': snapshot})
        main.put_backtest_note(self.note_id, payload, self.db)
        self.assertEqual(main.get_backtest_note(self.note_id,self.db)['snapshot']['charts'],charts)
        charts['daily']['macd'] = []
        with self.assertRaises(ValidationError):
            main.BacktestNotePayload(**{**self.payload, 'snapshot': snapshot})
