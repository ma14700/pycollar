import sys
import unittest
from pathlib import Path

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from core.blind_training import build
from core.database import BlindExercise
from routers import blind_training as api


def bars(index):
    x = pd.Series(range(100, 100+len(index)), index=index)
    return pd.DataFrame(dict(Open=x, High=x+1, Low=x-12, Close=x, OpenInterest=x*10))


def sample(hour):
    t = pd.Timestamp('2026-05-12') + pd.Timedelta(hours=hour)
    h = bars(pd.date_range(end=t + pd.Timedelta(hours=6), periods=221, freq='h'))
    d = bars(pd.date_range(end='2026-05-15', periods=300))
    return build('JM', 'test', h, d, 1, set())[0]


class BlindPractice(unittest.TestCase):
    def test_cutoff(self):
        for hour, day in [(1,11), (15,11), (22,12)]:
            at, q = sample(hour)
            self.assertEqual(at.hour, hour)
            self.assertEqual(q['dailyDates'][-1], f'2026-05-{day}')
            self.assertEqual(len(q['daily']), 72)
            self.assertEqual(len(q['hour']), 72)
            self.assertEqual(q['hour'][-1]['Close'], 314)
            self.assertEqual(q['future'][0]['Close'], 315)
            self.assertEqual(len(q['future']), 6)
            self.assertEqual(q['reference']['signal'], '多')

    def test_lock_and_review(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        BlindExercise.__table__.create(engine)
        at, q = sample(15)
        with Session(engine) as db:
            db.add(BlindExercise(id='demo', symbol='JM', at=at, snapshot=q))
            db.commit()
            for body in [api.read('demo', db), api.listing('JM', db)[0]]:
                self.assertFalse({'future','reference','dates','at','dailyDates','result'} & body.keys())
            self.assertEqual(api.export('JM', db), [])
            form = api.Answer(direction='多', reason='回踩', exit='固定阻撑', stop=320, target=330)
            with self.assertRaises(HTTPException) as err:
                api.answer('demo', form, db)
            self.assertEqual(err.exception.status_code, 422)
            form.stop = 300
            self.assertEqual(api.answer('demo', form, db)['result']['close'], 320)
            with self.assertRaises(HTTPException) as err:
                api.answer('demo', form, db)
            self.assertEqual(err.exception.status_code, 409)
            api.memo('demo', api.Note(memo='复盘'), db)
        with Session(engine) as db:
            saved, = api.export('JM', db)
            self.assertEqual(saved['memo'], '复盘')
            self.assertEqual(saved['answer']['reason'], '回踩')
            self.assertEqual(saved['future'], q['future'])
            self.assertFalse(api.export('FU', db))
